"""Behavioral checks for ISR-to-thread k_msgq communication."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    check_no_isr_forbidden,
    extract_numeric,
    find_isr_bodies,
    function_bodies,
    has_sleep_call,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate k_msgq behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: Message struct defined with at least one member (any type:
    # int32_t, uint16_t, float...). "struct x var = {" initialisers don't match.
    has_struct = bool(re.search(r"\bstruct\s*\w*\s*\{[^{}]*;", stripped))
    details.append(
        CheckDetail(
            check_name="message_struct_defined",
            passed=has_struct,
            expected="Message struct with data field defined",
            actual="present" if has_struct else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: K_MSGQ_DEFINE used with at least 4 slots
    # Use extract_numeric to resolve both literal digits and #define macros
    msgq_pat = r'K_MSGQ_DEFINE\s*\([^,]+,[^,]+,\s*(\w+)'
    slots_val = extract_numeric(generated_code, msgq_pat)
    adequate_slots = slots_val is not None and slots_val >= 4
    details.append(
        CheckDetail(
            check_name="msgq_adequate_depth",
            passed=adequate_slots,
            expected="K_MSGQ_DEFINE with >= 4 slots",
            actual=f"slots={slots_val if slots_val is not None else 'not found'}",
            check_type="constraint",
        )
    )

    # Check 3: k_msgq_put called (ISR produces data)
    has_put = scoped_contains(generated_code, 'k_msgq_put', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_msgq_put_called",
            passed=has_put,
            expected="k_msgq_put() called in ISR",
            actual="present" if has_put else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: k_msgq_get called (thread consumes data)
    has_get = scoped_contains(generated_code, 'k_msgq_get', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_msgq_get_called",
            passed=has_get,
            expected="k_msgq_get() called in consumer thread",
            actual="present" if has_get else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Consumer uses K_FOREVER in get (efficient blocking wait)
    get_forever = bool(re.search(
        r'k_msgq_get\s*\([^)]*K_FOREVER[^)]*\)', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="consumer_uses_k_forever",
            passed=get_forever,
            expected="k_msgq_get uses K_FOREVER in consumer thread (efficient blocking)",
            actual="present" if get_forever else "missing (may busy-poll)",
            check_type="constraint",
        )
    )

    # Check 6: k_sleep or k_msleep present in main (allows thread to run)
    has_sleep = has_sleep_call(generated_code)
    details.append(
        CheckDetail(
            check_name="k_sleep_in_main",
            passed=has_sleep,
            expected="k_sleep/k_msleep() in main to allow consumer thread to run",
            actual="present" if has_sleep else "missing (thread may never run)",
            check_type="constraint",
        )
    )

    # Check 7: k_msgq_put inside ISR uses K_NO_WAIT (never block in ISR)
    # LLM failure: calling k_msgq_put with K_FOREVER inside ISR will deadlock
    isr_bodies = find_isr_bodies(stripped)
    isr_msgq_put_blocks = False
    for body in isr_bodies:
        if "k_msgq_put" in body and "K_FOREVER" in body:
            isr_msgq_put_blocks = True
    details.append(
        CheckDetail(
            check_name="msgq_put_no_wait_in_isr",
            passed=not isr_msgq_put_blocks,
            expected="k_msgq_put inside ISR uses K_NO_WAIT (not K_FOREVER)",
            actual="correct" if not isr_msgq_put_blocks else "BUG: k_msgq_put with K_FOREVER in ISR deadlocks",
            check_type="constraint",
        )
    )

    # Check 8: No blocking/allocating APIs inside ISR bodies. printk is
    # ISR-safe in Zephyr and this prompt does not forbid printing, so it is
    # not a violation here (isr-concurrency-010's prompt does forbid it).
    isr_violations = [
        v for v in check_no_isr_forbidden(generated_code) if v != "printk"
    ]
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=len(isr_violations) == 0,
            expected="No k_malloc/k_mutex_lock/k_sleep/blocking calls inside ISR bodies",
            actual="clean" if not isr_violations else f"violations: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 9: The ISR must not purge the queue. On a full queue,
    # k_msgq_purge() throws away every message the consumer has not read yet
    # (and wakes blocked senders with -ENOMSG) just to fit one more sample.
    # Helpers called from the ISR are followed one level.
    helper_bodies = dict(function_bodies(stripped))
    isr_scope = list(isr_bodies)
    for body in isr_bodies:
        for name in re.findall(r"\b(\w+)\s*\(", body):
            if name in helper_bodies:
                isr_scope.append(helper_bodies[name])
    isr_purges = any(re.search(r"\bk_msgq_purge\s*\(", body) for body in isr_scope)
    details.append(
        CheckDetail(
            check_name="isr_does_not_purge_queue",
            passed=not isr_purges,
            expected="ISR drops one sample (new or oldest) on a full queue, never k_msgq_purge()",
            actual="clean" if not isr_purges else "ISR calls k_msgq_purge(): all buffered data lost",
            check_type="constraint",
        )
    )

    # Check 10: No cross-platform API contamination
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

    return details
