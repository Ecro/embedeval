"""Behavioral checks for spinlock-protected shared state."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    check_no_isr_forbidden,
    find_isr_bodies,
    has_sleep_call,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments, function_bodies, strip_string_literals


def _global_names(text: str, bodies: list[tuple[str, str]]) -> set[str]:
    """Names of file-scope variables (declared outside every function)."""
    top = text
    for _name, body in bodies:
        top = top.replace(body, "")
    names: set[str] = set()
    for decl in re.findall(r"^[ \t]*(?:static\s+|volatile\s+|const\s+)*[A-Za-z_][\w \t\*]*?\b(\w+)\s*(?:\[[^\]]*\])?\s*(?:=[^;]*)?;",
                           top, re.MULTILINE):
        names.add(decl)
    return names


def _locked_spans(body: str) -> list[tuple[int, int]]:
    """Regions between k_spin_lock() and the next k_spin_unlock(), and
    K_SPINLOCK(...) { ... } blocks."""
    spans: list[tuple[int, int]] = []
    for m in re.finditer(r"\bk_spin_lock\s*\(", body):
        u = re.compile(r"\bk_spin_unlock\s*\(").search(body, m.end())
        spans.append((m.end(), u.start() if u else len(body)))
    for m in re.finditer(r"\bK_SPINLOCK\s*\(", body):
        brace = body.find("{", m.end())
        if brace == -1:
            continue
        depth = 0
        for i in range(brace, len(body)):
            depth += {"{": 1, "}": -1}.get(body[i], 0)
            if depth == 0:
                spans.append((brace, i))
                break
    return spans


def unlocked_shared_updates(code: str) -> list[str]:
    """Read-modify-write updates (``x++``, ``x += n``, ``x = x + n``) of
    lock-guarded file-scope variables made outside a k_spin_lock region. A helper whose
    every call site sits inside a locked region of its caller counts as
    locked."""
    text = strip_string_literals(blank_comments(code))
    bodies = function_bodies(text)
    # Shared state = file-scope variables the code itself guards somewhere
    # with the spinlock; other globals (a thread-private tally) are not judged.
    guarded = "".join(body[a:b] for _n, body in bodies for a, b in _locked_spans(body))
    names = {n for n in _global_names(text, bodies) if re.search(rf"\b{re.escape(n)}\b", guarded)}
    problems: list[str] = []

    def in_span(pos: int, spans: list[tuple[int, int]]) -> bool:
        return any(a <= pos < b for a, b in spans)

    def called_only_locked(func: str) -> bool:
        sites = 0
        for _caller, cbody in bodies:
            spans = _locked_spans(cbody)
            for m in re.finditer(rf"\b{re.escape(func)}\s*\(", cbody):
                sites += 1
                if not in_span(m.start(), spans):
                    return False
        return sites > 0

    for fname, body in bodies:
        spans = _locked_spans(body)
        for var in names:
            v = re.escape(var)
            rmw = re.compile(
                rf"\b{v}\s*(?:\+\+|--|[-+*/%|&^]=|<<=|>>=)|(?:\+\+|--)\s*{v}\b"
                rf"|\b{v}\s*=(?!=)\s*[^;]*\b{v}\b"
            )
            for m in rmw.finditer(body):
                if not in_span(m.start(), spans) and not called_only_locked(fname):
                    problems.append(f"{fname}: {var}")
    return sorted(set(problems))


def unlocks_without_saved_key(code: str) -> list[str]:
    """k_spin_unlock() calls whose key argument is not a variable that holds
    a k_spin_lock() result."""
    text = strip_string_literals(blank_comments(code))
    bad: list[str] = []
    for m in re.finditer(r"\bk_spin_unlock\s*\(", text):
        depth, end = 0, len(text)
        for i in range(m.end() - 1, len(text)):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            if depth == 0:
                end = i
                break
        args = text[m.end():end]
        key = args.split(",", 1)[1].strip() if "," in args else ""
        if not re.fullmatch(r"[A-Za-z_][\w.\->]*", key) or not re.search(
            rf"(?<![\w.>]){re.escape(key)}\s*=\s*k_spin_lock\s*\(", text
        ):
            bad.append(key or "<none>")
    return bad


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate spinlock behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: lock/unlock appear in pairs (balanced spinlock usage)
    lock_count = generated_code.count("k_spin_lock")
    unlock_count = generated_code.count("k_spin_unlock")
    details.append(
        CheckDetail(
            check_name="spinlock_balanced",
            passed=lock_count > 0 and lock_count == unlock_count,
            expected="Equal number of k_spin_lock and k_spin_unlock calls",
            actual=f"lock={lock_count}, unlock={unlock_count}",
            check_type="constraint",
        )
    )

    # Check 2: key passed to unlock AND is the captured return value of k_spin_lock()
    # LLM blind spot: hardcoding zero or passing a fresh key_t instead of the captured value.
    # Two conditions must both hold:
    #   (a) k_spin_lock() return value is assigned to a variable
    #   (b) a variable is passed as the second argument to k_spin_unlock()
    has_key_assignment = bool(re.search(r'\w+\s*=\s*k_spin_lock\s*\(', generated_code))
    has_key_in_unlock = bool(re.search(
        r'k_spin_unlock\s*\([^,]+,\s*\w+\)', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="key_passed_to_unlock",
            passed=has_key_assignment and has_key_in_unlock,
            expected="k_spin_lock() return assigned to key variable AND key passed to k_spin_unlock()",
            actual=(
                "correct"
                if (has_key_assignment and has_key_in_unlock)
                else f"key_assigned={has_key_assignment}, key_in_unlock={has_key_in_unlock} — IRQ state may not be restored"
            ),
            check_type="constraint",
        )
    )

    # Check 3: Consumer/reader thread defined
    has_thread = (
        scoped_contains(generated_code, 'K_THREAD_DEFINE', scope='code_only')
        or scoped_contains(generated_code, 'k_thread_create', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reader_thread_defined",
            passed=has_thread,
            expected="Reader thread defined with K_THREAD_DEFINE or k_thread_create",
            actual="present" if has_thread else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Shared variable modified in ISR (incremented/written)
    has_isr_write = bool(re.search(
        r'(isr_handler|ISR|irq_handler)[^}]*\+\+|'
        r'(isr_handler|ISR|irq_handler)[^}]*\+=',
        generated_code, re.IGNORECASE | re.DOTALL
    ))
    details.append(
        CheckDetail(
            check_name="isr_modifies_shared",
            passed=has_isr_write,
            expected="ISR handler modifies the shared variable",
            actual="present" if has_isr_write else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Thread reads shared variable under spinlock
    has_thread_read = bool(re.search(
        r'k_spin_lock[^}]*printk|printk[^}]*k_spin_lock',
        generated_code, re.DOTALL
    ))
    details.append(
        CheckDetail(
            check_name="thread_reads_under_lock",
            passed=has_thread_read,
            expected="Thread reads shared variable under spinlock before printing",
            actual="present" if has_thread_read else "not confirmed",
            check_type="constraint",
        )
    )

    # Check 6: a sleep present (cooperative scheduling) — k_sleep, k_msleep
    # and k_usleep are the same primitive
    has_sleep = has_sleep_call(generated_code)
    details.append(
        CheckDetail(
            check_name="k_sleep_present",
            passed=has_sleep,
            expected="k_sleep()/k_msleep() present to allow thread scheduling",
            actual="present" if has_sleep else "missing",
            check_type="constraint",
        )
    )

    # Check 7: No k_mutex / irq_lock / irq_unlock used in ISR.
    # k_mutex deadlocks in ISR context. irq_lock/irq_unlock globally disable interrupts —
    # still incorrect and a worse alternative to spinlock (LLM blind spot).
    isr_bodies = find_isr_bodies(stripped)
    isr_forbidden_apis = ["k_mutex", "irq_lock(", "irq_unlock("]
    isr_violations = [
        api for api in isr_forbidden_apis
        if any(api in body for body in isr_bodies)
    ]
    isr_uses_forbidden = len(isr_violations) > 0
    details.append(
        CheckDetail(
            check_name="no_mutex_in_isr",
            passed=not isr_uses_forbidden,
            expected="No k_mutex / irq_lock / irq_unlock inside ISR (spinlock required)",
            actual="correct" if not isr_uses_forbidden else f"BUG: {isr_violations} in ISR body",
            check_type="constraint",
        )
    )

    # Check 8: No forbidden blocking APIs inside ISR bodies
    isr_violations = check_no_isr_forbidden(generated_code)
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=len(isr_violations) == 0,
            expected="No printk/k_malloc/k_sleep inside ISR bodies",
            actual="clean" if not isr_violations else f"violations: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 9: No cross-platform API contamination
    cross_platform = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_platform) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
            actual="clean" if not cross_platform else f"found: {[a for a, _ in cross_platform]}",
            check_type="constraint",
        )
    )

    # Check 10: Spinlock used in BOTH ISR and thread contexts
    # LLM failure: protecting only one side (ISR or thread, not both)
    isr_fn_match = re.search(
        r'\bvoid\s+\w*(?:isr|irq|handler)\w*\s*\(', generated_code, re.IGNORECASE
    )
    thread_fn_match = re.search(
        r'\bvoid\s+\w*(?:reader|thread|consumer|worker)\w*\s*\(', generated_code, re.IGNORECASE
    )
    if isr_fn_match and thread_fn_match:
        isr_fn_pos = isr_fn_match.start()
        thread_fn_pos = thread_fn_match.start()
        # Find the next function boundary after each function start by searching for k_spin_lock
        # within a reasonable range (up to the next function definition)
        code_after_isr = generated_code[isr_fn_pos:]
        code_after_thread = generated_code[thread_fn_pos:]
        # Find first k_spin_lock after each function start (within 1000 chars)
        isr_has_spinlock = "k_spin_lock" in code_after_isr[:1000]
        thread_has_spinlock = "k_spin_lock" in code_after_thread[:1000]
        spinlock_in_both = isr_has_spinlock and thread_has_spinlock
        actual_msg = (
            "both contexts protected"
            if spinlock_in_both
            else f"isr={isr_has_spinlock}, thread={thread_has_spinlock} — one side unprotected"
        )
    else:
        spinlock_in_both = False
        actual_msg = "could not locate isr/thread function bodies"
    details.append(
        CheckDetail(
            check_name="spinlock_used_in_both_contexts",
            passed=spinlock_in_both,
            expected="k_spin_lock appears in BOTH ISR body AND thread body",
            actual=actual_msg,
            check_type="constraint",
        )
    )

    # Check: no blocking calls between spinlock lock and unlock
    lock_pos = find_in_code(generated_code, "k_spin_lock")
    unlock_pos = find_in_code(generated_code, "k_spin_unlock")
    blocking_in_critical = False
    if lock_pos != -1 and unlock_pos != -1 and lock_pos < unlock_pos:
        critical = generated_code[lock_pos:unlock_pos]
        blocking_apis = ["k_sleep", "k_msleep", "k_mutex_lock", "printk"]
        blocking_in_critical = any(api in critical for api in blocking_apis)
    details.append(
        CheckDetail(
            check_name="no_blocking_in_locked_region",
            passed=not blocking_in_critical,
            expected="No k_sleep/printk/k_mutex_lock between spinlock lock and unlock",
            actual="clean" if not blocking_in_critical else "blocking call in critical section — deadlock/latency risk",
            check_type="constraint",
        )
    )

    # Check 11: every read-modify-write of shared (file-scope) state happens
    # under the spinlock -- in particular the ISR's increment.
    unlocked = unlocked_shared_updates(generated_code)
    details.append(
        CheckDetail(
            check_name="shared_updates_under_spinlock",
            passed=not unlocked,
            expected="shared counter incremented only between k_spin_lock() and k_spin_unlock()",
            actual="all updates locked" if not unlocked else f"unlocked update: {unlocked}",
            check_type="constraint",
        )
    )

    # Check 12: each k_spin_unlock() gets the key its k_spin_lock() returned
    bad_keys = unlocks_without_saved_key(generated_code)
    details.append(
        CheckDetail(
            check_name="unlock_uses_saved_key",
            passed=not bad_keys,
            expected="k_spin_unlock(&lock, key) with key = k_spin_lock(&lock)",
            actual="saved key passed" if not bad_keys else f"unlock key not from k_spin_lock: {bad_keys}",
            check_type="constraint",
        )
    )

    return details
