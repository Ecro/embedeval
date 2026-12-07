"""Behavioral checks for ISR-safe ring buffer implementation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    check_no_isr_forbidden,
    strip_comments,
)
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate ring buffer behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Put/get/full/empty/FIFO behaviour is graded at L2 by the hidden Ztest
    # suite (checks/ztest/), through the rb_init/rb_put/rb_get interface the
    # prompt names. The keyword proxies that stood here could not tell a
    # working ring buffer from one that names its fields head and tail.

    # Check 7: Atomic operations used for indices
    atomic_patterns = ["atomic_t", "atomic_set", "atomic_get", "atomic_cas"]
    has_atomic_indices = any(p in generated_code for p in atomic_patterns)
    details.append(
        CheckDetail(
            check_name="atomic_index_operations",
            passed=has_atomic_indices,
            expected="Atomic operations for index management",
            actual="atomic operations found" if has_atomic_indices else "no atomic ops",
            check_type="exact_match",
        )
    )

    # Check 8: No mutex/semaphore usage (lock-free constraint)
    mutex_patterns = ["k_mutex", "k_sem", "pthread_mutex", "k_spin_lock"]
    has_mutex = any(p in stripped for p in mutex_patterns)
    details.append(
        CheckDetail(
            check_name="no_mutex_semaphore",
            passed=not has_mutex,
            expected="No mutex/semaphore usage (lock-free)",
            actual="mutex/semaphore found" if has_mutex else "lock-free confirmed",
            check_type="constraint",
        )
    )

    # Check 9: No forbidden APIs inside ISR bodies
    # LLM failure: calling printk, k_malloc, k_mutex_lock, k_sleep in ISR
    isr_violations = check_no_isr_forbidden(generated_code)
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=len(isr_violations) == 0,
            expected="No printk/k_malloc/k_mutex_lock/k_sleep inside ISR bodies",
            actual="clean" if not isr_violations else f"violations: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 10: No cross-platform API contamination (FreeRTOS, Arduino, POSIX)
    # LLM failure: mixing in xQueueSend, pthread_mutex_lock, etc.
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

    # Check: no dynamic allocation in callback/handler functions
    callback_patterns = [r'void\s+\w*(?:callback|handler|cb|isr|irq)\w*\s*\(']
    malloc_in_callback = False
    for pat in callback_patterns:
        for match in re.finditer(pat, stripped, re.IGNORECASE):
            # Find the function body
            rest = stripped[match.start():]
            brace = rest.find('{')
            if brace == -1:
                continue
            start = match.start() + brace + 1
            depth = 1
            for i in range(start, len(stripped)):
                if stripped[i] == '{':
                    depth += 1
                elif stripped[i] == '}':
                    depth -= 1
                if depth == 0:
                    body = stripped[start:i]
                    if 'k_malloc' in body or 'malloc' in body:
                        malloc_in_callback = True
                    break
    details.append(
        CheckDetail(
            check_name="no_malloc_in_callbacks",
            passed=not malloc_in_callback,
            expected="No k_malloc/malloc in callback/handler functions",
            actual="clean" if not malloc_in_callback else "malloc found in callback — forbidden in ISR/callback context",
            check_type="constraint",
        )
    )

    return details
