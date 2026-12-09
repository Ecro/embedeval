"""Behavioral checks for thread-safe singleton initialization."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies

_CALL = re.compile(r"\b(\w+)\s*\(")


def _clean(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code)


def _args_at(code: str, open_paren: int) -> list[str]:
    """Top-level argument texts of the call whose ``(`` is at ``open_paren``."""
    depth, cur, args = 0, "", []
    for ch in code[open_paren:]:
        if ch == "(":
            depth += 1
            if depth == 1:
                continue
        elif ch == ")":
            depth -= 1
            if depth == 0:
                args.append(cur.strip())
                return args
        if ch == "," and depth == 1:
            args.append(cur.strip())
            cur = ""
            continue
        cur += ch
    return args


def _block_after(body: str, pos: int) -> tuple[int, int]:
    """(start, end) of the ``{...}`` block or single statement after ``pos``."""
    j = pos + re.match(r"\s*", body[pos:]).end()
    if j < len(body) and body[j] == "{":
        depth = 0
        for k in range(j, len(body)):
            depth += {"{": 1, "}": -1}.get(body[k], 0)
            if depth == 0:
                return j, k + 1
        return j, len(body)
    end = body.find(";", j)
    return j, len(body) if end == -1 else end + 1


def _getter(code: str) -> tuple[str, str] | None:
    """(name, body) of the function that locks and re-checks ``initialized``."""
    for name, body in function_bodies(code):
        if re.search(r"\bk_mutex_lock\s*\(", body) and re.search(r"\binitialized\b", body):
            return name, body
    return None


def _second_check_block(body: str) -> str | None:
    """Body of the ``if (!initialized)`` taken under the lock."""
    lock = re.search(r"\bk_mutex_lock\s*\(", body)
    if not lock:
        return None
    cond = re.compile(r"\bif\s*\(\s*(?:!\s*initialized|initialized\s*==\s*(?:false|0))\s*\)")
    m = cond.search(body, lock.end())
    if not m:
        return None
    start, end = _block_after(body, m.end())
    return body[start:end]


def _resource_writes_after_flag(code: str) -> list[str]:
    """Stores to the singleton made after ``initialized`` is published."""
    clean = _clean(code)
    found = _getter(clean)
    if not found:
        return []
    _name, body = found
    block = _second_check_block(body)
    if block is None:
        return []
    flag = re.search(r"\binitialized\s*=\s*(?:true|1)\b", block)
    if not flag:
        return []
    returned = re.findall(r"\breturn\s*&\s*(\w+)", body)
    after = block[flag.end():]
    bad = []
    for res in set(returned):
        r = re.escape(res)
        for pat in (
            rf"\b{r}\s*(?:\.|->|\[)[^;=]*?(?:[-+*/|&^]?=(?!=)|\+\+|--)",
            rf"(?:\+\+|--)\s*{r}\b",
            rf"\b{r}\s*=(?!=)",
            rf"\b\w+\s*\(\s*&\s*{r}\b",
        ):
            m = re.search(pat, after)
            if m:
                bad.append(m.group(0).strip())
    return bad


def _return_while_locked(code: str) -> bool:
    """A ``return`` between k_mutex_lock and the unlock that follows it."""
    clean = _clean(code)
    found = _getter(clean)
    if not found:
        return False
    _name, body = found
    for lock in re.finditer(r"\bk_mutex_lock\s*\(", body):
        unlock = re.search(r"\bk_mutex_unlock\s*\(", body[lock.end():])
        window = body[lock.end(): lock.end() + unlock.start()] if unlock else body[lock.end():]
        if re.search(r"\breturn\b", window):
            return True
    return False


def _threads_using_getter(code: str) -> tuple[int, int]:
    """(thread instances, instances whose entry reaches the getter)."""
    clean = _clean(code)
    found = _getter(clean)
    if not found:
        return 0, 0
    getter = found[0]
    bodies = dict(function_bodies(clean))

    def reaches(name: str, budget: int, seen: frozenset) -> bool:
        body = bodies.get(name)
        if body is None:
            return False
        for m in _CALL.finditer(body):
            callee = m.group(1)
            if callee == getter:
                return True
            if budget > 0 and callee in bodies and callee not in seen:
                if reaches(callee, budget - 1, seen | {callee}):
                    return True
        return False

    entries = []
    for api, index in (("K_THREAD_DEFINE", 2), ("k_thread_create", 3)):
        for m in re.finditer(rf"\b{api}\s*\(", clean):
            args = _args_at(clean, m.end() - 1)
            if len(args) > index:
                entries.append(re.sub(r"[^\w]", "", args[index]))
    return len(entries), sum(1 for e in entries if reaches(e, 2, frozenset({e})))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate double-check locking pattern correctness."""
    details: list[CheckDetail] = []

    # Check 1: Double-check pattern — initialized checked BEFORE and AFTER lock
    # Count occurrences of the initialized flag being checked
    init_checks = len(re.findall(r"\binitialized\b", generated_code))
    has_double_check = init_checks >= 2
    details.append(
        CheckDetail(
            check_name="double_check_pattern",
            passed=has_double_check,
            expected="initialized flag checked at least twice (before lock and under lock)",
            actual=f"initialized referenced {init_checks} times",
            check_type="constraint",
        )
    )

    # Check 2: First check before lock (fast path)
    # Pattern: if (initialized) return ... before k_mutex_lock
    first_check_pos = find_in_code(generated_code, "initialized")
    lock_pos = find_in_code(generated_code, "k_mutex_lock")
    has_fast_path = first_check_pos != -1 and lock_pos != -1 and first_check_pos < lock_pos
    details.append(
        CheckDetail(
            check_name="fast_path_before_lock",
            passed=has_fast_path,
            expected="initialized checked BEFORE k_mutex_lock (fast path)",
            actual="fast path present" if has_fast_path else "no fast path before lock",
            check_type="constraint",
        )
    )

    # Check 3: Second check under lock (prevents double init)
    # Pattern: k_mutex_lock ... if (!initialized) ... initialized = true
    under_lock_pattern = re.search(
        r"k_mutex_lock.*?if\s*\(\s*!?\s*initialized\s*\)",
        generated_code,
        re.DOTALL,
    )
    has_second_check = under_lock_pattern is not None
    details.append(
        CheckDetail(
            check_name="second_check_under_lock",
            passed=has_second_check,
            expected="initialized re-checked under k_mutex_lock",
            actual="second check found" if has_second_check else "no second check under lock",
            check_type="constraint",
        )
    )

    # Check 4: initialized set to true during init
    has_set_true = bool(
        re.search(r"initialized\s*=\s*true", generated_code)
        or re.search(r"initialized\s*=\s*1\b", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="initialized_flag_set",
            passed=has_set_true,
            expected="initialized flag set to true after init",
            actual="present" if has_set_true else "missing (infinite re-init?)",
            check_type="constraint",
        )
    )

    # (Removed 2026-12: `volatile_on_initialized_flag`. Prompt requirement 3
    # says "Declare a static bool variable initialized = false", so the check
    # failed every submission that followed the prompt to the letter, and
    # `volatile` does not make double-checked locking safe anyway — it orders
    # neither the resource stores before the flag store nor the reader's
    # loads. Measuring safe publication needs a prompt that asks for it.)

    # Check 6: get_resource (or equivalent) function returns pointer
    has_get_fn = bool(
        re.search(r"\*\s*get_\w+\s*\(|get_resource|get_singleton|get_instance", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="getter_function_present",
            passed=has_get_fn,
            expected="get_resource() or equivalent function returning pointer",
            actual="present" if has_get_fn else "missing",
            check_type="exact_match",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Check: the flag is published only after the resource is filled in, so
    # a fast-path reader never sees a half-initialised singleton.
    late_writes = _resource_writes_after_flag(generated_code)
    details.append(CheckDetail(
        check_name="flag_published_after_init",
        passed=not late_writes,
        expected="initialized = true set after every write to the resource",
        actual="ok" if not late_writes else f"resource written after the flag: {late_writes}",
        check_type="constraint",
    ))

    # Check: no return between k_mutex_lock and k_mutex_unlock in the getter
    # (returning there leaves init_mutex held).
    returns_locked = _return_while_locked(generated_code)
    details.append(CheckDetail(
        check_name="no_return_while_locked",
        passed=not returns_locked,
        expected="init_mutex unlocked on every path out of the getter",
        actual="ok" if not returns_locked else "returns while init_mutex is held",
        check_type="constraint",
    ))

    # Check: both threads obtain the resource through the getter (requirement
    # 6); a thread that reads the struct directly can see it uninitialised.
    n_threads, n_using = _threads_using_getter(generated_code)
    threads_ok = n_threads < 2 or n_using >= 2
    details.append(CheckDetail(
        check_name="threads_use_getter",
        passed=threads_ok,
        expected="At least two threads obtain the resource by calling the getter",
        actual=f"{n_using} of {n_threads} thread instances call the getter",
        check_type="constraint",
    ))

    return details
