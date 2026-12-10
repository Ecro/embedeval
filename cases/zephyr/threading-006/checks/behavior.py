"""Behavioral checks for deadlock-free multi-mutex acquisition."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import api_called_repeatedly
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import function_bodies
from embedeval.check_utils import scoped_contains


_OUTPUT = re.compile(
    r"\b(?:printk|printf|puts|LOG_INF|LOG_DBG|LOG_WRN|LOG_ERR|uart_poll_out)\s*\("
)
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


def _thread_entries(code: str) -> list[str]:
    """Entry functions of K_THREAD_DEFINE / k_thread_create instances."""
    entries = []
    for api, index in (("K_THREAD_DEFINE", 2), ("k_thread_create", 3)):
        for m in re.finditer(rf"\b{api}\s*\(", code):
            args = _args_at(code, m.end() - 1)
            if len(args) > index:
                entries.append(re.sub(r"[^\w]", "", args[index]))
    return entries


def _drop_exit_branches(body: str) -> str:
    """Blank ``if`` blocks that leave the path (return/continue/break/goto).

    Their unlocks belong to an error path (a failed or timed-out lock), not to
    the path that goes on to do the work.
    """
    out = body
    for m in re.finditer(r"\bif\s*\(", body):
        depth, i = 1, m.end()
        while i < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[i], 0)
            i += 1
        rest = re.match(r"\s*", body[i:])
        j = i + rest.end()
        if j < len(body) and body[j] == "{":
            d, k = 0, j
            for k in range(j, len(body)):
                d += {"{": 1, "}": -1}.get(body[k], 0)
                if d == 0:
                    break
            end = k
        else:
            end = body.find(";", j)
            end = len(body) if end == -1 else end
        block = body[j : end + 1]
        if re.search(r"\b(?:return|continue|break|goto)\b", block):
            out = out[:j] + " " * len(block) + out[j + len(block) :]
    return out


def _held_at_output(code: str) -> dict[str, list[int | None]]:
    """For each thread entry: mutexes held at each output call on its path
    (``None`` marks a lock taken, so lock-free threads can be told apart).

    Helper calls are inlined (two levels), so ``acquire_both()`` /
    ``release_both()`` helpers count as the locks they take.
    """
    clean = _clean(code)
    bodies = {name: _drop_exit_branches(body) for name, body in function_bodies(clean)}

    def walk(body: str, held: int, budget: int, seen: frozenset, prints: list) -> int:
        for m in _CALL.finditer(body):
            name = m.group(1)
            if name == "k_mutex_lock":
                held += 1
                prints.append(None)
            elif name == "k_mutex_unlock":
                held -= 1
            elif _OUTPUT.match(body, m.start()):
                prints.append(held)
            elif budget > 0 and name in bodies and name not in seen:
                held = walk(bodies[name], held, budget - 1, seen | {name}, prints)
        return held

    result: dict[str, list[int | None]] = {}
    for entry in _thread_entries(clean):
        if entry in bodies:
            prints: list[int | None] = []
            walk(bodies[entry], 0, 2, frozenset({entry}), prints)
            result[entry] = prints
    return result


def _unchecked_timed_lock_sites(clean: str) -> list[tuple[int, str]]:
    """(offset, label) of k_mutex_lock calls with a finite timeout whose result is discarded."""
    bad = []
    for m in re.finditer(r"\bk_mutex_lock\s*\(", clean):
        args = _args_at(clean, m.end() - 1)
        if len(args) < 2:
            continue
        timeout = args[1]
        define = re.search(rf"#\s*define\s+{re.escape(timeout)}\s+(.+)", clean)
        if define:
            timeout = define.group(1).strip()
        if timeout == "K_FOREVER":
            continue
        before = clean[: m.start()].rstrip()
        before = re.sub(r"\(\s*void\s*\)$", "", before).rstrip()
        if not before or before[-1] in ";{}" or re.search(r"\b(?:else|do)$", before):
            bad.append((m.start(), f"k_mutex_lock(..., {args[1]})"))
    return bad


def _mutex_name(arg: str) -> str:
    return re.sub(r"[&\s()]", "", arg)


def _gated_sites(clean: str) -> set[int]:
    """Offsets of k_mutex_lock(&M, ...) calls that cannot fail for want of M.

    Walks every thread entry (helpers inlined two levels, exit branches
    dropped) recording the mutexes held at each lock/unlock. A lock of M taken
    while holding G cannot find M owned by another thread when every lock of
    M anywhere happens with G held and M is always released before G: G
    then serialises all holders of M, so a timed (or K_NO_WAIT) lock of M
    always succeeds and its unchecked result is harmless.
    """
    raw = dict(function_bodies(clean))
    bodies = {name: _drop_exit_branches(body) for name, body in raw.items()}
    offsets = {name: clean.find(body) for name, body in raw.items()}
    locks: list[tuple[str, frozenset, int]] = []  # (M, held before, site offset)
    unlocks: list[tuple[str, frozenset]] = []  # (G, held before)

    def walk(name: str, held: list[str], budget: int, seen: frozenset) -> None:
        body = bodies[name]
        for m in _CALL.finditer(body):
            call = m.group(1)
            if call in ("k_mutex_lock", "k_mutex_unlock"):
                args = _args_at(body, m.end() - 1)
                if not args:
                    continue
                mutex = _mutex_name(args[0])
                if call == "k_mutex_lock":
                    base = offsets[name]
                    locks.append((mutex, frozenset(held), base + m.start() if base >= 0 else -1))
                    held.append(mutex)
                else:
                    unlocks.append((mutex, frozenset(held)))
                    if mutex in held:
                        held.remove(mutex)
            elif budget > 0 and call in bodies and call not in seen:
                walk(call, held, budget - 1, seen | {call})

    entries = [e for e in _thread_entries(clean) if e in bodies]
    if not entries:
        return set()
    for entry in entries:
        walk(entry, [], 2, frozenset({entry}))
    gated = set()
    for mutex, held, site in locks:
        for gate in held - {mutex}:
            if all(gate in h for m, h, _s in locks if m == mutex) and all(
                mutex not in h for g, h in unlocks if g == gate
            ):
                gated.add(site)
                break
    return gated


def _unchecked_timed_locks(code: str) -> list[str]:
    """k_mutex_lock calls with a finite timeout whose result is discarded,
    except where another mutex serialises every holder (see _gated_sites)."""
    clean = _clean(code)
    sites = _unchecked_timed_lock_sites(clean)
    if not sites:
        return []
    gated = _gated_sites(clean)
    return [label for offset, label in sites if offset not in gated]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate lock ordering to prevent deadlock."""
    details: list[CheckDetail] = []

    # Check 1: Lock order A-before-B in both thread functions
    # LLM failure: thread_two locks B first (creating circular wait with thread_one)
    # Find positions of mutex_a and mutex_b lock calls
    lock_a_positions = [m.start() for m in re.finditer(r"k_mutex_lock\s*\(\s*&?\s*mutex_a\b", generated_code)]
    lock_b_positions = [m.start() for m in re.finditer(r"k_mutex_lock\s*\(\s*&?\s*mutex_b\b", generated_code)]

    # For each lock_a, the nearest subsequent lock_b should come after it
    lock_order_correct = True
    if lock_a_positions and lock_b_positions:
        for pos_a in lock_a_positions:
            # Check if there's a lock_b that comes after this lock_a
            # and before the next lock_a
            next_a = min((p for p in lock_a_positions if p > pos_a), default=len(generated_code))
            b_after_a = any(pos_a < p < next_a for p in lock_b_positions)
            if not b_after_a:
                lock_order_correct = False
                break
    else:
        # Could not determine — look for generic mutex names
        lock_order_correct = len(lock_a_positions) >= 2 or len(lock_b_positions) >= 2

    details.append(
        CheckDetail(
            check_name="lock_order_a_before_b",
            passed=lock_order_correct,
            expected="mutex_a locked BEFORE mutex_b in both threads",
            actual="consistent A-B ordering" if lock_order_correct else "inconsistent ordering (deadlock risk)",
            check_type="constraint",
        )
    )

    # Check 2: Unlock order B-before-A (reverse of lock order)
    unlock_a_positions = [m.start() for m in re.finditer(r"k_mutex_unlock\s*\(\s*&?\s*mutex_a\b", generated_code)]
    unlock_b_positions = [m.start() for m in re.finditer(r"k_mutex_unlock\s*\(\s*&?\s*mutex_b\b", generated_code)]

    # Each unlock_b should come before the nearest unlock_a after it
    unlock_order_correct = True
    if unlock_b_positions and unlock_a_positions:
        for pos_b in unlock_b_positions:
            next_b = min((p for p in unlock_b_positions if p > pos_b), default=len(generated_code))
            a_after_b = any(pos_b < p < next_b for p in unlock_a_positions)
            if not a_after_b:
                unlock_order_correct = False
                break
    else:
        unlock_order_correct = len(unlock_a_positions) >= 1 or len(unlock_b_positions) >= 1

    details.append(
        CheckDetail(
            check_name="unlock_order_b_before_a",
            passed=unlock_order_correct,
            expected="mutex_b unlocked BEFORE mutex_a (reverse of lock order)",
            actual="reverse unlock order confirmed" if unlock_order_correct else "wrong unlock order",
            check_type="constraint",
        )
    )

    # Check 3: Both threads defined
    # "Two threads" means two thread instances, not two entry functions:
    # two K_THREAD_DEFINE()s sharing one worker that takes the locks in the
    # same global order is the cleanest deadlock-free design. Count
    # instances: K_THREAD_DEFINE call sites plus k_thread_create call sites
    # (a k_thread_create reached repeatedly counts as two).
    blanked = re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), blank_comments(generated_code)
    )
    defines = re.findall(r"\bK_THREAD_DEFINE\s*\(\s*(\w+)\s*,[^,]*,\s*(\w+)", blanked)
    creates = len(re.findall(r"\bk_thread_create\s*\(", blanked))
    if creates == 1 and api_called_repeatedly(generated_code, "k_thread_create"):
        creates = 2
    has_two_threads = len(defines) + creates >= 2
    thread_fns = [entry for _tid, entry in defines]
    details.append(
        CheckDetail(
            check_name="two_thread_functions",
            passed=has_two_threads,
            expected="At least two threads (K_THREAD_DEFINE / k_thread_create instances)",
            actual=f"K_THREAD_DEFINE entries={thread_fns}, k_thread_create={creates}",
            check_type="exact_match",
        )
    )

    # Check 4: K_FOREVER used as lock timeout (not K_NO_WAIT which could starve)
    has_forever = scoped_contains(generated_code, 'K_FOREVER', scope='code_only')
    details.append(
        CheckDetail(
            check_name="lock_with_k_forever",
            passed=has_forever,
            expected="K_FOREVER used as mutex timeout",
            actual="present" if has_forever else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Threads loop (work is repeated)
    has_loop = bool(re.search(r"while\s*\(\s*(?:1|true)\s*\)", generated_code))
    details.append(
        CheckDetail(
            check_name="threads_loop",
            passed=has_loop,
            expected="Threads repeat in a loop",
            actual="loop found" if has_loop else "no loop (single shot?)",
            check_type="constraint",
        )
    )

    # Check 6: Consistent lock order across threads — Factor D3 Deadlock
    # Groups k_mutex_lock call sequences and verifies all multi-lock sequences are identical
    import re as _re
    lock_calls = _re.findall(r'k_mutex_lock\s*\(\s*&?\s*(\w+)', generated_code)
    lock_sequences: list[tuple[str, ...]] = []
    current_seq: list[str] = []
    for name in lock_calls:
        if name in current_seq:
            lock_sequences.append(tuple(current_seq))
            current_seq = [name]
        else:
            current_seq.append(name)
    if current_seq:
        lock_sequences.append(tuple(current_seq))
    multi_lock_seqs = [s for s in lock_sequences if len(s) >= 2]
    consistent = len(set(multi_lock_seqs)) <= 1 if multi_lock_seqs else True
    details.append(CheckDetail(
        check_name="consistent_lock_order",
        passed=consistent,
        expected="All threads acquire mutexes in consistent order (deadlock prevention)",
        actual="consistent" if consistent else f"inconsistent lock orders: {set(multi_lock_seqs)}",
        check_type="constraint",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Check: every thread prints while it holds both mutexes (requirement 3).
    # Helpers that take/release the locks are inlined; error branches that
    # leave the path (a failed timed lock) do not count as releases.
    held = _held_at_output(generated_code)
    lockers = {entry: prints for entry, prints in held.items() if None in prints}
    if lockers:
        not_holding = [
            entry for entry, prints in lockers.items()
            if not any(h is not None and h >= 2 for h in prints)
        ]
        prints_ok = not not_holding
    else:
        not_holding = []
        prints_ok = True
    details.append(CheckDetail(
        check_name="prints_while_holding_both",
        passed=prints_ok,
        expected="Each thread prints while it holds both mutexes",
        actual="ok" if prints_ok else f"threads printing without both mutexes held: {not_holding}",
        check_type="constraint",
    ))

    # Check: a lock with a finite timeout must have its result checked —
    # otherwise the thread works without the mutex and later unlocks a mutex
    # it does not own. Exempt: a lock that cannot fail because every holder of
    # that mutex first takes the same outer mutex (consistent lock order).
    unchecked = _unchecked_timed_locks(generated_code)
    details.append(CheckDetail(
        check_name="timed_lock_result_checked",
        passed=not unchecked,
        expected="k_mutex_lock() with a finite timeout has its return value checked",
        actual="ok" if not unchecked else f"result ignored: {unchecked}",
        check_type="constraint",
    ))

    return details
