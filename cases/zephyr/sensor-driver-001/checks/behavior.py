"""Behavioral checks for Zephyr sensor API temperature read."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import extract_function_body, strip_string_literals
from embedeval.check_utils import (
    check_no_cross_platform_apis,
    has_error_check,
    has_sleep_call,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import find_in_code


def _result_checked(code: str, api: str, *, scope: str | None = None) -> bool:
    """True when every call to ``api`` (in ``scope``'s body, if given) has its result tested.

    Accepts a direct test (``if (api() < 0)``, ``if (api())``, ``return api();``)
    or ``ret = api(...)`` / ``int ret = api(...)`` / ``ret |= api(...)`` followed by a test of ``ret``
    (if/while/switch condition, a comparison, or ``return ret``) before ``ret``
    is reassigned. ``(void)api();`` and a bare call are not tests.
    """
    code = strip_string_literals(strip_comments(code))
    if scope is not None:
        code = extract_function_body(code, scope) or ""
    sites = list(re.finditer(rf"\b{api}\s*\(", code))
    if not sites:
        return False
    for site in sites:
        before = code[max(0, site.start() - 200): site.start()]
        stmt = re.split(r"[;{}]", before)[-1]
        if re.search(r"\b(?:if|while|switch|return)\b", stmt) or re.search(
            r"[!=<>]=|[<>!]|&&|\|\||\?", stmt
        ):
            continue
        m = re.search(r"\b(\w+)\s*[|&+]?=\s*(?:\([^()]*\)\s*)?$", stmt)
        if not m:
            return False
        var = m.group(1)
        rest = code[site.end():]
        reassign = re.search(rf"\b{var}\s*=[^=]", rest)
        window = rest[: reassign.start()] if reassign else rest[:800]
        tested = (
            re.search(rf"\b(?:if|while|switch)\s*\([^;{{]*\b{var}\b", window)
            or re.search(rf"\b{var}\s*(?:[!=]=|[<>]=?)|(?:[!=]=|[<>]=?)\s*{var}\b", window)
            or re.search(rf"\breturn\s+\(?\s*{var}\b", window)
        )
        if not tested:
            return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate sensor behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: fetch before get (mandatory ordering)
    # (LLM failure: calling channel_get without fetch)
    fetch_pos = find_in_code(generated_code, "sensor_sample_fetch")
    get_pos = find_in_code(generated_code, "sensor_channel_get")
    details.append(
        CheckDetail(
            check_name="fetch_before_get",
            passed=fetch_pos != -1 and get_pos != -1 and fetch_pos < get_pos,
            expected="sensor_sample_fetch() before sensor_channel_get()",
            actual="correct" if fetch_pos < get_pos else "wrong order",
            check_type="constraint",
        )
    )

    # Check 2: device_is_ready check
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() before sensor operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Uses SENSOR_CHAN_AMBIENT_TEMP (correct channel)
    has_temp_chan = scoped_contains(generated_code, 'SENSOR_CHAN_AMBIENT_TEMP', scope='code_only')
    details.append(
        CheckDetail(
            check_name="correct_temp_channel",
            passed=has_temp_chan,
            expected="SENSOR_CHAN_AMBIENT_TEMP for temperature",
            actual="present" if has_temp_chan else "wrong channel",
            check_type="exact_match",
        )
    )

    # Check 4: Error handling for fetch and get
    has_err = has_error_check(generated_code)
    details.append(
        CheckDetail(
            check_name="sensor_error_handling",
            passed=has_err,
            expected="Error checks on sensor API returns",
            actual="present" if has_err else "missing",
            check_type="constraint",
        )
    )

    # Check 4b/4c: each sensor call's own result is tested (prompt 4b, 4d).
    # has_error_check above passes on any "< 0" in the file, so ignoring one
    # of the two results still passed.
    for api, name in (
        ("sensor_sample_fetch", "fetch_result_checked"),
        ("sensor_channel_get", "channel_get_result_checked"),
    ):
        ok = _result_checked(generated_code, api)
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=f"return value of every {api}() call tested",
                actual="tested" if ok else "result ignored",
                check_type="constraint",
            )
        )

    # Check 5: Periodic read in loop (not one-shot)
    stripped = strip_comments(generated_code)
    has_loop = "while" in stripped or "for" in stripped
    has_sleep = has_sleep_call(generated_code)
    details.append(
        CheckDetail(
            check_name="periodic_read_loop",
            passed=has_loop and has_sleep,
            expected="Periodic sensor read with sleep",
            actual=f"loop={has_loop}, sleep={has_sleep}",
            check_type="constraint",
        )
    )

    # Check 6: sensor value converted for display (val1/val2 extraction)
    # (LLM failure: printing the raw struct pointer or ignoring val1/val2 fields)
    # Field access through a struct or a pointer (`temp.val1`, `t->val1`);
    # comments and strings do not count.
    has_conversion = bool(re.search(
        r"(?:\.|->)\s*val[12]\b|\bsensor_value_to_\w+\s*\(",
        strip_string_literals(strip_comments(generated_code)),
    ))
    details.append(CheckDetail(
        check_name="raw_to_physical_conversion",
        passed=has_conversion,
        expected="Sensor value fields (val1/val2) used for physical unit conversion",
        actual="conversion found" if has_conversion else "no sensor value field access",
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
