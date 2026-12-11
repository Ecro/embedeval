"""Behavioral checks for multi-channel accelerometer read."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import extract_function_body, strip_comments, strip_string_literals
from embedeval.check_utils import check_no_cross_platform_apis, has_sleep_call
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow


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
    """Validate multi-channel sensor read behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: sensor_sample_fetch called only once per iteration
    # (LLM failure: calling fetch 3 times, once per channel)
    # Count actual call sites: comments and string literals (a doc comment
    # naming the API, an error printk) are not calls.
    fetch_code = strip_string_literals(strip_comments(generated_code))
    fetch_call_lines = [
        line.strip()
        for line in fetch_code.splitlines()
        for _ in re.finditer(r"\bsensor_sample_fetch\s*\(", line)
    ]
    fetch_call_count = len(fetch_call_lines)
    details.append(
        CheckDetail(
            check_name="single_fetch_per_cycle",
            passed=fetch_call_count == 1,
            expected="sensor_sample_fetch() called exactly once per loop iteration (1 call site)",
            actual=f"found {fetch_call_count} call site(s): {fetch_call_lines}",
            check_type="constraint",
        )
    )

    # Check 2: All three channels read from single fetch snapshot
    all_channels = all(
        ch in generated_code
        for ch in ["SENSOR_CHAN_ACCEL_X", "SENSOR_CHAN_ACCEL_Y", "SENSOR_CHAN_ACCEL_Z"]
    )
    details.append(
        CheckDetail(
            check_name="all_three_channels_read",
            passed=all_channels,
            expected="SENSOR_CHAN_ACCEL_X, Y, and Z all read",
            actual="all present" if all_channels else "missing one or more channels",
            check_type="constraint",
        )
    )

    # Check 3: fetch before any channel_get (correct ordering), judged on
    # the calls: a `chans[] = { SENSOR_CHAN_ACCEL_X, ... }` table declared
    # above the fetch is not a channel read.
    fetch_first = ordered_in_call_flow(
        generated_code, ["sensor_sample_fetch"], ["sensor_channel_get"]
    )
    details.append(
        CheckDetail(
            check_name="fetch_before_channel_get",
            passed=fetch_first,
            expected="sensor_sample_fetch() before sensor_channel_get()",
            actual="correct" if fetch_first else "wrong order",
            check_type="constraint",
        )
    )

    # Check 4: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() called before sensor operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Periodic loop with sleep
    has_loop = scoped_contains(generated_code, 'while', scope='code_only')
    has_sleep = has_sleep_call(generated_code)
    details.append(
        CheckDetail(
            check_name="periodic_loop",
            passed=has_loop and has_sleep,
            expected="Periodic read loop with k_sleep()",
            actual=f"loop={has_loop}, sleep={has_sleep}",
            check_type="constraint",
        )
    )

    # Check 6: Error handling present
    has_err = scoped_contains(generated_code, '< 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="error_handling",
            passed=has_err,
            expected="Error checks on sensor API return values",
            actual="present" if has_err else "missing",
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

    # Every sensor_channel_get() result is tested (prompt 6): a failed axis
    # read must not be returned as a valid measurement.
    get_ok = _result_checked(generated_code, "sensor_channel_get")
    details.append(CheckDetail(
        check_name="channel_get_results_checked",
        passed=get_ok,
        expected="return value of every sensor_channel_get() call tested",
        actual="tested" if get_ok else "an axis read's result is ignored",
        check_type="constraint",
    ))

    return details
