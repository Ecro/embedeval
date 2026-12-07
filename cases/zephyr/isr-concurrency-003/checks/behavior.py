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

    return details
