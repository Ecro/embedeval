"""Behavioral checks for hardware counter with alarm application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import strip_comments, strip_string_literals


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate counter alarm behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: counter_start called before counter_set_channel_alarm
    # AI failure: setting alarm before starting counter
    start_pos = find_in_code(generated_code, "counter_start")
    alarm_pos = find_in_code(generated_code, "counter_set_channel_alarm")
    start_before_alarm = (
        start_pos != -1 and alarm_pos != -1 and start_pos < alarm_pos
    )
    details.append(
        CheckDetail(
            check_name="counter_started_before_alarm",
            passed=start_before_alarm,
            expected="counter_start() called before counter_set_channel_alarm()",
            actual="correct order" if start_before_alarm else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Alarm callback is assigned (not NULL)
    # AI failure: omitting callback entirely or setting callback=NULL
    # Designated initializer (`.callback = cb,`) or member assignment
    # (`alarm_cfg.callback = cb;`), on code only; NULL / 0 is not a callback.
    cb_code = strip_string_literals(strip_comments(generated_code))
    callback_values = [
        v.strip()
        for v in re.findall(r"(?:\.|->)\s*callback\s*=(?!=)\s*([^,;}\n]+)", cb_code)
    ]
    callback_assigned = any(
        not re.fullmatch(r"\(?\s*(?:NULL|0|\(\s*void\s*\*\s*\)\s*0)\s*\)?", v)
        for v in callback_values
    )
    details.append(
        CheckDetail(
            check_name="alarm_callback_not_null",
            passed=bool(callback_assigned),
            expected="Alarm callback assigned (not NULL) in counter_alarm_cfg",
            actual="assigned" if callback_assigned else "NULL or missing",
            check_type="constraint",
        )
    )

    # Check 3: Uses counter_us_to_ticks for tick conversion (not hardcoded ticks)
    # AI failure: using raw tick values or k_ms_to_cyc macros
    has_tick_conversion = scoped_contains(generated_code, 'counter_us_to_ticks', scope='code_only')
    details.append(
        CheckDetail(
            check_name="uses_tick_conversion",
            passed=has_tick_conversion,
            expected="counter_us_to_ticks() used for time-to-ticks conversion",
            actual="present" if has_tick_conversion else "missing - may use hardcoded ticks",
            check_type="constraint",
        )
    )

    # Check 4: device_is_ready called before counter operations
    ready_pos = find_in_code(generated_code, "device_is_ready")
    start_pos2 = find_in_code(generated_code, "counter_start")
    ready_before_start = (
        ready_pos != -1 and start_pos2 != -1 and ready_pos < start_pos2
    )
    details.append(
        CheckDetail(
            check_name="ready_check_before_counter_ops",
            passed=ready_before_start,
            expected="device_is_ready() checked before counter_start()",
            actual="correct order" if ready_before_start else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 5: Alarm callback has correct signature (device, chan_id, ticks, user_data)
    has_alarm_sig = bool(
        re.search(
            r"\w+\s*\(\s*const\s+struct\s+device\s*\*",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="alarm_callback_signature",
            passed=has_alarm_sig,
            expected="Alarm callback takes const struct device * as first parameter",
            actual="correct" if has_alarm_sig else "wrong or missing signature",
            check_type="exact_match",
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
