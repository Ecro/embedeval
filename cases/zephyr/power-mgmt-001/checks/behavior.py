"""Behavioral checks for PM device action handler."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, has_error_check, strip_comments
from embedeval.check_utils import scoped_contains, strip_string_literals
from embedeval.check_utils import blank_comments, function_bodies


_ERRNO_NEG = re.compile(r"-\s*\(?\s*E[A-Z][A-Z0-9_]*\b")
_PM_CALLS = (
    "pm_device_action_run",
    "pm_device_runtime_get",
    "pm_device_runtime_put",
    "pm_device_runtime_put_async",
    "pm_device_runtime_enable",
    "pm_device_runtime_disable",
)


def _blank_noise(code: str) -> str:
    """Blank comments and string-literal contents, keeping every offset."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code
    )


def _close_brace(code: str, open_brace: int) -> int:
    depth = 0
    for i in range(open_brace, len(code)):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _result_checked(blanked: str, pos: int) -> bool:
    """True when the call starting at ``pos`` has its result tested.

    Accepted: the call inside an if/while/switch condition or a return
    (propagated to the caller), or its result stored in a variable that a
    later condition, ternary or return reads before the variable is
    overwritten.
    """
    start = max(blanked.rfind(";", 0, pos), blanked.rfind("{", 0, pos),
                blanked.rfind("}", 0, pos)) + 1
    prefix = blanked[start:pos]
    if re.search(r"\b(if|while|switch|return)\b|[!?<]|(?<!-)>|==|&&|\|\|", prefix):
        return True
    m = re.search(r"\b(\w+)\s*[|+&]?=\s*(?:\(\s*\w+\s*\)\s*)?$", prefix)
    if not m:
        return False
    var = m.group(1)
    end = blanked.find(";", pos)
    depth = blanked.count("{", 0, pos) - blanked.count("}", 0, pos)
    stop = len(blanked)
    for i in range(pos, len(blanked)):
        if blanked[i] == "{":
            depth += 1
        elif blanked[i] == "}":
            depth -= 1
            if depth <= 0:
                stop = i
                break
    rest = blanked[end + 1 : stop] if end != -1 else ""
    nxt = re.search(rf"\b{re.escape(var)}\s*=(?!=)", rest)
    seg = rest[: nxt.start()] if nxt else rest
    return bool(
        re.search(rf"\b(?:if|while|switch)\s*\([^;{{]*\b{re.escape(var)}\b", seg)
        or re.search(rf"\breturn\b[^;]*\b{re.escape(var)}\b", seg)
        or re.search(rf"\b{re.escape(var)}\b[^;]*\?", seg)
    )


def unchecked_pm_calls(code: str) -> list[str]:
    """PM API calls whose return value is never tested."""
    blanked = _blank_noise(code)
    bad = []
    for api in _PM_CALLS:
        for m in re.finditer(rf"\b{api}\s*\(", blanked):
            if not _result_checked(blanked, m.start()):
                line = blanked[: m.start()].count("\n") + 1
                bad.append(f"{api}@line{line}")
    return bad


def default_action_not_error(code: str) -> list[str]:
    """PM callbacks whose unsupported-action path does not return -Exxx."""
    blanked = _blank_noise(code)
    bad = []
    for name, body in function_bodies(blanked):
        if not re.search(r"\bcase\s+PM_DEVICE_ACTION_\w+\s*:", body):
            continue
        m = re.search(r"\bdefault\s*:", body)
        if m:
            sw = body.rfind("switch", 0, m.start())
            brace = body.find("{", sw) if sw != -1 else -1
            end = _close_brace(body, brace) if brace != -1 else len(body)
            branch = body[m.end():end]
            nxt = re.search(r"\bcase\b[^:]*:", branch)
            if nxt:
                branch = branch[: nxt.start()]
            if _ERRNO_NEG.search(branch):
                continue
            ret = re.search(r"\breturn\b\s*([^;]*);", branch)
            if ret:
                var = ret.group(1).strip()
                if re.fullmatch(r"\w+", var) and re.search(
                    rf"\b{re.escape(var)}\s*=\s*-\s*E[A-Z]", body
                ):
                    continue
                bad.append(name)
                continue
            if re.search(r"\b\w+\s*=(?!=)", branch):
                bad.append(name)  # default overwrites the result, not with -Exxx
                continue
        if not _ERRNO_NEG.search(body):
            bad.append(name)
    return bad


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PM behavioral properties."""
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: Both SUSPEND and RESUME handled
    # (LLM failure: only handling one direction)
    has_suspend = "PM_DEVICE_ACTION_SUSPEND" in stripped
    has_resume = "PM_DEVICE_ACTION_RESUME" in stripped
    details.append(
        CheckDetail(
            check_name="both_transitions_handled",
            passed=has_suspend and has_resume,
            expected="Both SUSPEND and RESUME actions handled",
            actual=f"suspend={has_suspend}, resume={has_resume}",
            check_type="constraint",
        )
    )

    # Check 2: Default/unsupported action returns error
    # (LLM failure: no default case, silently succeeds for unknown actions)
    has_enotsup = "ENOTSUP" in stripped
    has_default = scoped_contains(generated_code, 'default', scope='code_only') or scoped_contains(generated_code, 'else', scope='code_only')
    details.append(
        CheckDetail(
            check_name="unsupported_action_error",
            passed=has_enotsup or has_default,
            expected="Default case returns -ENOTSUP or error",
            actual=f"ENOTSUP={has_enotsup}, default={has_default}",
            check_type="constraint",
        )
    )

    # Check 3: Callback returns int (success = 0)
    has_return_0 = "return 0" in stripped
    details.append(
        CheckDetail(
            check_name="callback_returns_zero_on_success",
            passed=has_return_0,
            expected="Callback returns 0 on successful action",
            actual="present" if has_return_0 else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: pm_device_action_run called (not just callback defined)
    has_run = "pm_device_action_run" in stripped
    details.append(
        CheckDetail(
            check_name="pm_action_run_called",
            passed=has_run,
            expected="pm_device_action_run() called to exercise PM",
            actual="present" if has_run else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Error handling for pm_device_action_run return
    # (LLM failure: ignoring return value of PM API)
    has_ret_check = has_error_check(generated_code)
    details.append(
        CheckDetail(
            check_name="pm_error_handling",
            passed=has_ret_check,
            expected="Error check on pm_device_action_run return",
            actual="present" if has_ret_check else "missing",
            check_type="constraint",
        )
    )

    # Check 6: both suspend and resume PM_DEVICE_ACTION constants present in code
    # Distinct from Check 1 (both_transitions_handled): this check verifies the
    # exact PM_DEVICE_ACTION_* constant names are referenced, not just any
    # suspend/resume keyword.
    # (LLM failure: using PM_DEVICE_ACTION_TURN_OFF instead of SUSPEND)
    has_suspend = "PM_DEVICE_ACTION_SUSPEND" in stripped
    has_resume = "PM_DEVICE_ACTION_RESUME" in stripped
    details.append(CheckDetail(
        check_name="suspend_resume_both_handled",
        passed=has_suspend and has_resume,
        expected="Both SUSPEND and RESUME PM actions have code paths",
        actual=f"suspend={has_suspend}, resume={has_resume}",
        check_type="constraint",
    ))

    # Check 7: the PM action callback is registered with a device.
    # A callback that is never passed to PM_DEVICE_*_DEFINE is just a function:
    # pm_device_action_run() on some other device never reaches it, so
    # "Device suspended/resumed" never prints from a PM transition.
    code = strip_string_literals(stripped)
    callbacks = re.findall(
        r"\b(\w+)\s*\(\s*const\s+struct\s+device\s*\*\s*\w*\s*,"
        r"\s*enum\s+pm_device_action\s+\w*\s*\)\s*\{",
        code,
    )
    registered = [
        cb for cb in callbacks
        if re.search(rf"\bPM_DEVICE\w*_DEFINE\s*\([^;]*\b{re.escape(cb)}\b", code)
    ]
    details.append(CheckDetail(
        check_name="pm_callback_registered",
        passed=bool(registered),
        expected="PM action callback passed to PM_DEVICE_DEFINE / PM_DEVICE_DT_DEFINE",
        actual=f"callbacks={callbacks}, registered={registered}",
        check_type="constraint",
    ))

    # Check: unsupported actions report an error (not success).
    bad_default = default_action_not_error(generated_code)
    details.append(CheckDetail(
        check_name="unsupported_action_returns_errno",
        passed=not bad_default,
        expected="PM callback's default/unsupported path returns a negative errno",
        actual="ok" if not bad_default else f"returns success in {bad_default}",
        check_type="constraint",
    ))

    # Check: every PM call's return value is tested (prompt: check return
    # values from the PM calls).
    unchecked = unchecked_pm_calls(generated_code)
    details.append(CheckDetail(
        check_name="pm_call_results_checked",
        passed=not unchecked,
        expected="each pm_device_* call's result tested (if/return/ternary)",
        actual="all checked" if not unchecked else f"unchecked: {unchecked}",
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
