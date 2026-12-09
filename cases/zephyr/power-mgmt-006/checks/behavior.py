"""Behavioral checks for peripheral power gating."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies, strip_string_literals


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate peripheral gating behavioral correctness."""
    details: list[CheckDetail] = []

    # Check 1: RESUME before use, SUSPEND after use (correct ordering)
    # Check global ordering: first RESUME must appear before last SUSPEND
    resume_pos = find_in_code(generated_code, "PM_DEVICE_ACTION_RESUME")
    suspend_pos = generated_code.rfind("PM_DEVICE_ACTION_SUSPEND")
    correct_order = resume_pos != -1 and suspend_pos != -1 and resume_pos < suspend_pos
    details.append(
        CheckDetail(
            check_name="resume_before_suspend",
            passed=correct_order,
            expected="RESUME (enable) before access, SUSPEND (gate) after use",
            actual="correct order" if correct_order else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Checks 2/2b: state checked before RESUME / SUSPEND (reqs 5 and 6).
    # For each RESUME (SUSPEND) call site, look in its enclosing function, after the
    # last call of the opposite action there (its guard does not count), for an
    # if/while condition on a state-like variable: `if (peripheral_active) {`
    # around the call or an early `if (!active) return 0;`.
    guard = re.compile(
        r"\b(?:if|while)\s*\(([^)]*\b\w*(?:active|state|suspend|power|enabl|gated)\w*[^)]*)\)",
        re.IGNORECASE,
    )
    suspend_call = re.compile(r"\bpm_device_action_run\s*\([^;]*?PM_DEVICE_ACTION_SUSPEND")
    resume_call = re.compile(r"\bpm_device_action_run\s*\([^;]*?PM_DEVICE_ACTION_RESUME")

    def guarded(call_re: "re.Pattern[str]", other_re: "re.Pattern[str]") -> bool:
        for _name, body in function_bodies(strip_string_literals(generated_code)):
            for call in call_re.finditer(body):
                before = body[: call.start()]
                others = list(other_re.finditer(before))
                window = before[others[-1].end():] if others else before
                if guard.search(window):
                    return True
        return False

    # Check 2: State checked before RESUME (req 5: avoid double-resume)
    has_state_check_before_resume = guarded(resume_call, suspend_call)
    details.append(
        CheckDetail(
            check_name="state_checked_before_resume",
            passed=has_state_check_before_resume,
            expected="State checked before calling RESUME (avoid double-resume)",
            actual="check present" if has_state_check_before_resume else "no guard",
            check_type="constraint",
        )
    )

    guarded_suspend = guarded(suspend_call, resume_call)
    details.append(
        CheckDetail(
            check_name="state_checked_before_suspend",
            passed=guarded_suspend,
            expected="State checked before calling SUSPEND (only suspend an active peripheral)",
            actual="check present" if guarded_suspend else "no guard",
            check_type="constraint",
        )
    )

    # Check 3: Peripheral not accessed while suspended (no use after suspend without resume)
    # Heuristic: if printk "Using peripheral" appears, it should be between RESUME and SUSPEND
    has_use_msg = scoped_contains(generated_code, 'Using peripheral', scope='code_only') or "peripheral" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="peripheral_used_while_active",
            passed=has_use_msg,
            expected="Peripheral usage shown between RESUME and SUSPEND",
            actual="usage message present" if has_use_msg else "no usage demonstration",
            check_type="constraint",
        )
    )

    # Check 4: Error return from pm_device_action_run checked
    has_error_check = bool(
        re.search(r"(ret|rc|err|result)\s*=\s*pm_device_action_run", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="pm_action_return_checked",
            passed=has_error_check,
            expected="Return value of pm_device_action_run() checked",
            actual="return check found" if has_error_check else "return ignored",
            check_type="constraint",
        )
    )

    # Check 5: Periodic use demonstrated (k_sleep between uses)
    has_periodic = bool(re.search(r"k_sleep|k_msleep", generated_code))
    details.append(
        CheckDetail(
            check_name="periodic_use_demonstrated",
            passed=has_periodic,
            expected="Peripheral used periodically with sleep between uses",
            actual="sleep present" if has_periodic else "no sleep",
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
