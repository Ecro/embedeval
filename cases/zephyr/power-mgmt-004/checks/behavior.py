"""Behavioral checks for PM device runtime enable/disable."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import strip_comments
from embedeval.check_utils import check_no_cross_platform_apis, has_error_check
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments, extract_function_body, function_bodies


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _result_checked(body: str, pos: int, api: str) -> bool:
    """Is the result of the ``api(`` call at ``pos`` in ``body`` tested?

    Accepts a call inside an if/while/switch condition, a returned result,
    and ``x = api(...)`` followed by a test of ``x`` before ``x`` is reassigned.
    """
    stmt_start = max(body.rfind(ch, 0, pos) for ch in ";{}") + 1
    head = body[stmt_start:pos]
    if re.search(r"\b(?:if|while|switch|return)\b", head):
        return True
    assign = re.search(r"(\w+)\s*=\s*(?:\([^()]*\)\s*)?$", head)
    if not assign:
        return False
    var = assign.group(1)
    rest = body[pos + len(api):]
    nxt = re.search(rf"\b{var}\s*=(?!=)", rest)
    window = rest[: nxt.start()] if nxt else rest
    return bool(
        re.search(
            rf"\b(?:if|while|switch)\s*\([^;{{]*\b{var}\b|\breturn\s+{var}\b"
            rf"|__ASSERT\w*\s*\([^;]*\b{var}\b",
            window,
        )
    )


def _brace_depth(body: str, pos: int) -> int:
    return body.count("{", 0, pos) - body.count("}", 0, pos)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PM runtime behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: pm_device_runtime_enable called before get/put
    # (LLM failure: calling get/put without enabling runtime PM first)
    enable_pos = find_in_code(generated_code, "pm_device_runtime_enable")
    get_pos = find_in_code(generated_code, "pm_device_runtime_get")
    enable_before_get = enable_pos >= 0 and get_pos >= 0 and enable_pos < get_pos
    details.append(
        CheckDetail(
            check_name="enable_before_get",
            passed=enable_before_get,
            expected="pm_device_runtime_enable() called before pm_device_runtime_get()",
            actual="correct order" if enable_before_get else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Every get is paired with a put (no reference leak)
    # (LLM failure: calling get without put — device never suspends)
    # Count real call sites: printk("pm_device_runtime_get failed") and
    # explanatory comments inflated the get side and made balanced code look
    # like a reference leak.
    call_text = strip_string_literals(strip_comments(generated_code))
    get_count = len(re.findall(r"pm_device_runtime_get\s*\(", call_text))
    put_count = len(re.findall(r"pm_device_runtime_put\s*\(", call_text))
    get_put_balanced = get_count > 0 and put_count >= get_count
    details.append(
        CheckDetail(
            check_name="get_put_balanced",
            passed=get_put_balanced,
            expected="pm_device_runtime_put() called as many times as get() (no ref leak)",
            actual=f"get={get_count}, put={put_count}",
            check_type="constraint",
        )
    )

    # Check 3: Return values checked for enable/get/put
    # (LLM failure: ignoring error returns from runtime PM API)
    has_ret_check = has_error_check(generated_code)
    details.append(
        CheckDetail(
            check_name="return_values_checked",
            passed=has_ret_check,
            expected="Return values of runtime PM calls checked for errors",
            actual="present" if has_ret_check else "missing",
            check_type="constraint",
        )
    )

    # Check 4: pm_device_runtime_disable called at end (cleanup)
    # (LLM failure: enabling runtime PM but never disabling it)
    has_disable = scoped_contains(generated_code, 'pm_device_runtime_disable', scope='code_only')
    details.append(
        CheckDetail(
            check_name="runtime_pm_disabled_at_end",
            passed=has_disable,
            expected="pm_device_runtime_disable() called for cleanup",
            actual="present" if has_disable else "missing",
            check_type="constraint",
        )
    )

    # Check 5: SUSPEND and RESUME PM actions handled in callback
    # (LLM failure: PM callback only handles one direction)
    has_suspend_handled = scoped_contains(generated_code, 'PM_DEVICE_ACTION_SUSPEND', scope='code_only')
    has_resume_handled = scoped_contains(generated_code, 'PM_DEVICE_ACTION_RESUME', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pm_callback_handles_both_directions",
            passed=has_suspend_handled and has_resume_handled,
            expected="PM callback handles both SUSPEND and RESUME",
            actual=f"suspend={has_suspend_handled}, resume={has_resume_handled}",
            check_type="constraint",
        )
    )

    # Check 6: enable/get/put results are checked (req 3), each one: a
    # failed get means the device is not active, a failed enable means
    # get/put act on a device without runtime PM.
    blanked = _blank_noise(generated_code)
    bodies = function_bodies(blanked)
    unchecked = []
    for api in ("pm_device_runtime_enable", "pm_device_runtime_get", "pm_device_runtime_put"):
        sites = [
            (body, m.start())
            for _name, body in bodies
            for m in re.finditer(rf"\b{api}\s*\(", body)
        ]
        if sites and not any(_result_checked(body, pos, api) for body, pos in sites):
            unchecked.append(api)
    details.append(
        CheckDetail(
            check_name="runtime_pm_results_checked",
            passed=not unchecked,
            expected="pm_device_runtime_enable/get/put results each checked",
            actual="all checked" if not unchecked else f"unchecked: {unchecked}",
            check_type="constraint",
        )
    )

    # Check 7: runtime PM is disabled on the normal path after the put
    # (req 3), not only inside an error branch.
    disabled_after_put = True
    for _name, body in bodies:
        puts = [m.start() for m in re.finditer(r"\bpm_device_runtime_put\s*\(", body)]
        if not puts:
            continue
        put = puts[0]
        disables = [
            m.start()
            for m in re.finditer(r"\bpm_device_runtime_disable\s*\(", body)
            if m.start() > put
        ]
        disabled_after_put = any(
            _brace_depth(body, d) <= _brace_depth(body, put) for d in disables
        )
        break
    details.append(
        CheckDetail(
            check_name="runtime_pm_disabled_after_put",
            passed=disabled_after_put,
            expected="pm_device_runtime_disable() called after the put on the success path",
            actual="present" if disabled_after_put else "only in error paths or missing",
            check_type="constraint",
        )
    )

    # Check 8: unsupported actions are rejected with an error (req 2).
    cb = extract_function_body(blanked, "my_pm_action")
    rejects = cb is None or "ENOTSUP" in cb
    details.append(
        CheckDetail(
            check_name="unsupported_action_rejected",
            passed=rejects,
            expected="my_pm_action returns -ENOTSUP for other actions",
            actual="present" if rejects else "unsupported actions not rejected",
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
