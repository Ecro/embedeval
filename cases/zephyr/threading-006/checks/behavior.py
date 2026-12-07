"""Behavioral checks for deadlock-free multi-mutex acquisition."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import api_called_repeatedly
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains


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

    return details
