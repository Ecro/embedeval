"""Behavioral checks for multi-timer coordination application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate multi-timer coordination behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # The three periods are measured by the hidden Ztest suite (counts against
    # elapsed time); a literal K_MSEC(100) match failed every #define'd period.

    # Check 4: atomic_inc used in timer callbacks, not ++ on shared state
    # AI failure: using counter++ in timer expiry without atomics
    uses_atomic_inc = scoped_contains(generated_code, 'atomic_inc', scope='code_only')
    uses_bare_increment = bool(
        re.search(r"(?:fast|mid|slow|count)\w*\s*\+\+", generated_code)
        and not uses_atomic_inc
    )
    details.append(
        CheckDetail(
            check_name="atomic_increment_in_callbacks",
            passed=uses_atomic_inc and not uses_bare_increment,
            expected="atomic_inc() used in timer callbacks (not bare ++ on shared state)",
            actual=(
                "correct atomic" if uses_atomic_inc
                else "bare ++ detected - race condition risk"
            ),
            check_type="constraint",
        )
    )

    # Check 5: Three separate expiry functions (one per timer)
    expiry_fn_count = len(re.findall(
        r"void\s+\w+\s*\(\s*struct\s+k_timer\s*\*", generated_code
    ))
    has_three_expiry = expiry_fn_count >= 3
    details.append(
        CheckDetail(
            check_name="three_expiry_functions",
            passed=has_three_expiry,
            expected="3 expiry functions defined (one per timer)",
            actual=f"{expiry_fn_count} expiry functions found",
            check_type="exact_match",
        )
    )

    # Check 6: Main loop uses k_sleep (not busy-wait between prints)
    has_sleep_in_loop = scoped_contains(generated_code, 'k_sleep', scope='code_only') and (
        scoped_contains(generated_code, 'while', scope='code_only') or scoped_contains(generated_code, 'for', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="main_loop_with_sleep",
            passed=has_sleep_in_loop,
            expected="Main loop uses k_sleep between counter prints",
            actual="present" if has_sleep_in_loop else "missing or busy-wait",
            check_type="constraint",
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

    return details
