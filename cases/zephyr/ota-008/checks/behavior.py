"""Behavioral checks for OTA rollback with timeout."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments

import re


def _eval_int_expr(expr: str, code: str, depth: int = 3) -> int | None:
    """Evaluate a small integer constant expression (digits, macros, + - * / ())."""
    expr = re.sub(r"\b(\d+)[uUlL]+\b", r"\1", expr.strip())

    def _sub(m: "re.Match[str]") -> str:
        val = _constant_value(code, m.group(0), depth - 1) if depth > 0 else None
        if val is None:
            raise ValueError(m.group(0))
        return str(val)

    try:
        expr = re.sub(r"\b[A-Za-z_]\w*\b", _sub, expr)
    except ValueError:
        return None
    if not re.fullmatch(r"[\d\s+\-*/()]+", expr):
        return None
    try:
        return int(eval(expr.replace("/", "//"), {"__builtins__": {}}))  # noqa: S307
    except Exception:
        return None


def _constant_value(code: str, name: str, depth: int = 3) -> int | None:
    """Value of ``#define name expr`` or ``const <int type> name = expr;``."""
    m = re.search(rf"^\s*#define\s+{re.escape(name)}\s+([^\n]+)", code, re.MULTILINE)
    if not m:
        m = re.search(rf"\bconst\s+[\w\s]*\b{re.escape(name)}\s*=\s*([^;]+);", code)
    return _eval_int_expr(m.group(1), code, depth) if m else None


def _confirm_timeout_ms(code: str) -> int | None:
    """CONFIRM_TIMEOUT_MS (the prompt's name), else the value added to
    k_uptime_get() for the deadline."""
    code = strip_comments(code)
    val = _constant_value(code, "CONFIRM_TIMEOUT_MS")
    if val is not None:
        return val
    m = re.search(r"k_uptime_get\s*\(\s*\)\s*\+\s*([^;]+);", code)
    return _eval_int_expr(m.group(1), code) if m else None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate OTA rollback timeout behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Timer/deadline started AFTER detecting unconfirmed image
    # (LLM failure: no deadline set, or set unconditionally before the check)
    confirmed_pos = find_in_code(generated_code, "boot_is_img_confirmed")
    deadline_pos = find_in_code(generated_code, "deadline")
    if deadline_pos == -1:
        deadline_pos = find_in_code(generated_code, "k_uptime_get")
    details.append(
        CheckDetail(
            check_name="timer_started_after_detection",
            passed=confirmed_pos != -1 and deadline_pos != -1 and confirmed_pos < deadline_pos,
            expected="Deadline/timer set AFTER boot_is_img_confirmed() detects unconfirmed image",
            actual="correct" if (confirmed_pos != -1 and deadline_pos != -1 and confirmed_pos < deadline_pos)
                   else "missing deadline or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: sys_reboot called on timeout — not just printk
    # (LLM failure: printing "timeout" but not actually resetting — MCUboot never rolls back)
    reboot_pos = find_in_code(generated_code, "sys_reboot")
    timeout_ref_pos = generated_code.lower().find("timeout")
    details.append(
        CheckDetail(
            check_name="reboot_on_timeout",
            passed=reboot_pos != -1 and timeout_ref_pos != -1,
            expected="sys_reboot() called when timeout occurs (not just a log message)",
            actual="correct" if (reboot_pos != -1 and timeout_ref_pos != -1)
                   else "missing — timeout logged but system never resets!",
            check_type="constraint",
        )
    )

    # Check 3: Timeout value is reasonable (5000..300000 ms).
    # (LLM failure: setting 0ms or negative timeout that fires immediately)
    # The value is resolved, not matched as text: "#define CONFIRM_TIMEOUT_MS  0"
    # (two spaces) or "(60 * 1000)" must be judged by what they evaluate to.
    timeout_ms = _confirm_timeout_ms(generated_code)
    reasonable_timeout = timeout_ms is not None and 5000 <= timeout_ms <= 300000
    details.append(
        CheckDetail(
            check_name="reasonable_timeout_value",
            passed=reasonable_timeout,
            expected="Confirm timeout resolves to 5000–300000 ms",
            actual=f"{timeout_ms} ms" if timeout_ms is not None else "timeout constant not found",
            check_type="constraint",
        )
    )

    # Check 4: self_test() runs before boot_write_img_confirmed()
    # (LLM failure: confirming immediately on boot without any self-test).
    # Call flow, not text offsets: the self_test() definition sits above
    # main and would otherwise satisfy "before" on its own.
    self_test_first = ordered_in_call_flow(
        generated_code, ["self_test"], ["boot_write_img_confirmed"]
    )
    details.append(
        CheckDetail(
            check_name="self_test_before_confirm",
            passed=self_test_first,
            expected="self_test() called before boot_write_img_confirmed()",
            actual="correct" if self_test_first
                   else "missing self-test or confirming before testing!",
            check_type="constraint",
        )
    )

    # Check 5: boot_is_img_confirmed checked first (conditional confirmation)
    # (LLM failure: unconditionally calling boot_write_img_confirmed every boot)
    has_conditional = (
        scoped_contains(generated_code, 'boot_is_img_confirmed', scope='code_only')
        and scoped_contains(generated_code, 'if', scope='code_only')
        and scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="conditional_confirmation",
            passed=has_conditional,
            expected="boot_write_img_confirmed() only called conditionally after check",
            actual="conditional (correct)" if has_conditional
                   else "unconditional — confirms on every boot!",
            check_type="constraint",
        )
    )

    # Check 6: self_test return value checked before confirming
    # (LLM failure: calling self_test() but ignoring its return, always confirming)
    self_test_ret_checked = (
        scoped_contains(generated_code, 'self_test', scope='code_only')
        and scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
        and (scoped_contains(generated_code, '!= 0', scope='code_only') or scoped_contains(generated_code, 'if (ret', scope='code_only') or scoped_contains(generated_code, '< 0', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="self_test_return_checked",
            passed=self_test_ret_checked,
            expected="self_test() return value checked before confirming (failure triggers rollback)",
            actual="present" if self_test_ret_checked else "missing (self-test result ignored!)",
            check_type="constraint",
        )
    )

    # Check 7: sys_reboot on self-test failure (not just return) — triggers MCUboot rollback
    # (LLM failure: returning from main on failure — doesn't trigger MCUboot rollback)
    reboot_on_fail = (
        scoped_contains(generated_code, 'self_test', scope='code_only')
        and scoped_contains(generated_code, 'sys_reboot', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reboot_on_self_test_failure",
            passed=reboot_on_fail,
            expected="sys_reboot() called on self-test failure to trigger MCUboot rollback",
            actual="present" if reboot_on_fail else "missing (return from main won't trigger rollback!)",
            check_type="constraint",
        )
    )

    # Check 8: boot_write_img_confirmed return value checked
    # (LLM failure: ignoring confirm failure — image not actually confirmed)
    confirm_err_checked = (
        scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
        and (scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="confirm_return_value_checked",
            passed=confirm_err_checked,
            expected="boot_write_img_confirmed() return value checked",
            actual="present" if confirm_err_checked else "missing (confirm may silently fail!)",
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
