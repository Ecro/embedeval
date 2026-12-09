"""Behavioral checks for sensor data-ready trigger."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import extract_function_body, strip_comments, strip_string_literals
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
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
    """Validate sensor trigger behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: device_is_ready before sensor_trigger_set
    # (LLM failure: setting trigger on an unconfirmed-ready device)
    ready_pos = find_in_code(generated_code, "device_is_ready")
    trigger_pos = find_in_code(generated_code, "sensor_trigger_set")
    details.append(
        CheckDetail(
            check_name="ready_before_trigger_set",
            passed=ready_pos != -1 and trigger_pos != -1 and ready_pos < trigger_pos,
            expected="device_is_ready() before sensor_trigger_set()",
            actual="correct" if (ready_pos != -1 and trigger_pos != -1 and ready_pos < trigger_pos) else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Callback contains sensor_sample_fetch
    # (LLM failure: empty callback or callback that only prints without fetching)
    has_fetch_in_callback = scoped_contains(generated_code, 'sensor_sample_fetch', scope='code_only')
    details.append(
        CheckDetail(
            check_name="fetch_in_callback",
            passed=has_fetch_in_callback,
            expected="sensor_sample_fetch() called inside trigger callback",
            actual="present" if has_fetch_in_callback else "missing (callback does not fetch data)",
            check_type="constraint",
        )
    )

    # Check 3: Uses SENSOR_TRIG_DATA_READY (not wrong trigger type)
    # (LLM failure: using SENSOR_TRIG_THRESHOLD or SENSOR_TRIG_TIMER instead)
    has_data_ready = scoped_contains(generated_code, 'SENSOR_TRIG_DATA_READY', scope='code_only')
    details.append(
        CheckDetail(
            check_name="correct_trigger_type",
            passed=has_data_ready,
            expected="SENSOR_TRIG_DATA_READY trigger type",
            actual="correct" if has_data_ready else "wrong trigger type used",
            check_type="exact_match",
        )
    )

    # Check 4: Error handling on sensor_trigger_set
    trigger_set_pos = find_in_code(generated_code, "sensor_trigger_set")
    has_trigger_err = trigger_set_pos != -1 and (
        "< 0" in generated_code[trigger_set_pos:trigger_set_pos + 200]
        or "!= 0" in generated_code[trigger_set_pos:trigger_set_pos + 200]
    )
    details.append(
        CheckDetail(
            check_name="trigger_set_error_handling",
            passed=has_trigger_err,
            expected="Return value of sensor_trigger_set() checked",
            actual="present" if has_trigger_err else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Main sleeps forever after trigger setup (event-driven, not polling)
    # (LLM failure: busy-polling in a loop instead of using trigger)
    has_sleep_forever = scoped_contains(generated_code, 'K_FOREVER', scope='code_only')
    details.append(
        CheckDetail(
            check_name="event_driven_sleep",
            passed=has_sleep_forever,
            expected="k_sleep(K_FOREVER) after trigger setup (event-driven)",
            actual="present" if has_sleep_forever else "missing (polling instead of event-driven?)",
            check_type="constraint",
        )
    )

    # Check: the callback tests each sensor call's own result (prompt 5a, 5b);
    # a failed fetch/get must not print a stale or uninitialised value.
    for api, name in (
        ("sensor_sample_fetch", "callback_fetch_result_checked"),
        ("sensor_channel_get", "callback_channel_get_result_checked"),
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
