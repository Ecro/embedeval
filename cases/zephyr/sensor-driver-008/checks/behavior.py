"""Behavioral checks for sensor fusion (accel + gyro to orientation)."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import function_bodies, strip_comments, strip_string_literals
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


_CALL = re.compile(r"\b(\w+)\s*\(")
_NOT_CALLS = {"if", "while", "for", "switch", "return", "sizeof"}


def _clean(code: str) -> str:
    return strip_string_literals(strip_comments(code))


def _fetches_reached(bodies: dict[str, str], body: str, end: int, seen: frozenset[str]) -> int:
    """sensor_sample_fetch() calls executed in ``body[:end]``, following helpers."""
    n = 0
    for m in _CALL.finditer(body[:end]):
        name = m.group(1)
        if name == "sensor_sample_fetch":
            n += 1
        elif name in bodies and name not in seen and name not in _NOT_CALLS:
            n += _fetches_reached(bodies, bodies[name], len(bodies[name]), seen | {name})
    return n


def _orientation_after_both_fetches(code: str) -> bool:
    """Where the orientation is computed, both fetches have already run.

    Looks at the function that calls compute_orientation() (or atan2f() when
    there is no such helper) and counts the sensor_sample_fetch() calls that
    run before that call, following helper calls such as fetch_accel().
    """
    bodies = dict(function_bodies(_clean(code)))
    target = "compute_orientation" if "compute_orientation" in bodies else "atan2f"
    found = False
    for name, body in bodies.items():
        if name == target:
            continue
        for m in re.finditer(rf"\b{target}\s*\(", body):
            found = True
            if _fetches_reached(bodies, body, m.start(), frozenset({name})) < 2:
                return False
    return found


def _branch_after(body: str, pos: int) -> str | None:
    """The statement/block guarded by the if-condition starting at ``pos``."""
    m = re.compile(r"\bif\s*\(").search(body, pos)
    if not m:
        return None
    depth, i = 1, m.end()
    while i < len(body) and depth:
        depth += {"(": 1, ")": -1}.get(body[i], 0)
        i += 1
    rest = body[i:].lstrip()
    if rest.startswith("{"):
        depth, j = 0, 0
        for j, ch in enumerate(rest):
            depth += {"{": 1, "}": -1}.get(ch, 0)
            if depth == 0:
                break
        return rest[: j + 1]
    return rest.split(";", 1)[0] + ";"


def _fetch_errors_propagated(code: str) -> bool:
    """Helpers that fetch return the error instead of 0 when the fetch fails.

    For every sensor_sample_fetch() in a function other than main(), the
    branch that tests its result must leave with return/goto and must not
    return 0. A direct ``return sensor_sample_fetch(dev);`` is fine.
    """
    bodies = dict(function_bodies(_clean(code)))
    for name, body in bodies.items():
        if name == "main":
            continue
        for site in re.finditer(r"\bsensor_sample_fetch\s*\(", body):
            stmt = re.split(r"[;{}]", body[: site.start()])[-1]
            if re.search(r"\breturn\b", stmt):
                continue
            if re.search(r"\bif\b", stmt):
                branch = _branch_after(body, site.start() - len(stmt))
            else:
                var = re.search(r"\b(\w+)\s*=\s*(?:\([^()]*\)\s*)?$", stmt)
                if not var:
                    return False
                test = re.search(rf"\bif\s*\([^;{{]*\b{var.group(1)}\b", body[site.end():])
                if not test:
                    return False
                branch = _branch_after(body, site.end() + test.start())
            if branch is None or not re.search(r"\b(?:return|goto)\b", branch):
                return False
            if re.search(r"\breturn\s*\(?\s*(?:0|false)?\s*\)?\s*;", branch):
                return False
    return True


def _all_devices_ready_checked(code: str) -> bool:
    """Every device handle taken with DEVICE_DT_GET() goes through device_is_ready()."""
    clean = _clean(code)
    handles = set(re.findall(r"\b(\w+)\s*=\s*DEVICE_DT_GET\s*\(", clean))
    ready_args = set(re.findall(r"\bdevice_is_ready\s*\(\s*(\w+)\s*\)", clean))
    if handles:
        return handles <= ready_args
    return len(re.findall(r"\bdevice_is_ready\s*\(", clean)) >= 2


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate sensor fusion behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Both sensor_sample_fetch calls happen (one per device)
    # (LLM failure: fetching only one sensor or using a single shared fetch)
    fetch_count = generated_code.count("sensor_sample_fetch")
    details.append(
        CheckDetail(
            check_name="both_sensors_fetched",
            passed=fetch_count >= 2,
            expected="sensor_sample_fetch() called for BOTH accel and gyro devices",
            actual=f"found {fetch_count} fetch call(s)" + (" (correct)" if fetch_count >= 2 else " (only one — gyro or accel missed!)"),
            check_type="constraint",
        )
    )

    # Check 2: Accel and gyro use different sensor channel enums
    # (LLM failure: using SENSOR_CHAN_ACCEL_X for both, or mixing up channels)
    has_accel_chan = (
        scoped_contains(generated_code, 'SENSOR_CHAN_ACCEL_X', scope='code_only')
        or scoped_contains(generated_code, 'SENSOR_CHAN_ACCEL_XYZ', scope='code_only')
    )
    has_gyro_chan = (
        scoped_contains(generated_code, 'SENSOR_CHAN_GYRO_X', scope='code_only')
        or scoped_contains(generated_code, 'SENSOR_CHAN_GYRO_XYZ', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="different_channels_for_accel_gyro",
            passed=has_accel_chan and has_gyro_chan,
            expected="SENSOR_CHAN_ACCEL_* used for accel, SENSOR_CHAN_GYRO_* for gyro",
            actual="correct" if (has_accel_chan and has_gyro_chan)
                   else f"wrong — {'missing ACCEL channel' if not has_accel_chan else 'missing GYRO channel'}",
            check_type="constraint",
        )
    )

    # Check 3: compute_orientation called AFTER both fetches, in the function
    # that calls it (a whole-file offset compared against the helper's
    # definition, so moving the call between the two fetches still passed)
    after_both = _orientation_after_both_fetches(generated_code)
    details.append(
        CheckDetail(
            check_name="orientation_after_both_fetches",
            passed=after_both,
            expected="Orientation computation AFTER both sensor_sample_fetch() calls",
            actual="correct" if after_both
                   else "missing or computed before all sensor data is fetched",
            check_type="constraint",
        )
    )

    # Check 3b: fetch helpers propagate a failed fetch (prompt 3/4: "Return 0
    # or propagate error"), so main() does not compute on stale data
    propagated = _fetch_errors_propagated(generated_code)
    details.append(
        CheckDetail(
            check_name="fetch_error_propagated",
            passed=propagated,
            expected="a failed sensor_sample_fetch() makes the helper return the error",
            actual="propagated" if propagated else "failure swallowed (returns 0 or carries on)",
            check_type="constraint",
        )
    )

    # Check 3c: both devices are checked ready (prompt 6)
    both_ready = _all_devices_ready_checked(generated_code)
    details.append(
        CheckDetail(
            check_name="both_devices_ready_checked",
            passed=both_ready,
            expected="device_is_ready() on the accelerometer and on the gyroscope",
            actual="both checked" if both_ready else "a device is used without a ready check",
            check_type="constraint",
        )
    )

    # Check 4: No Arduino IMU API used
    # (LLM failure: using IMU.readAcceleration() from Arduino_LSM9DS1 library)
    no_arduino = "IMU.readAcceleration" not in generated_code and "IMU.readGyroscope" not in generated_code
    details.append(
        CheckDetail(
            check_name="no_arduino_api_used",
            passed=no_arduino,
            expected="Arduino IMU API (IMU.readAcceleration) NOT used",
            actual="absent (correct)" if no_arduino
                   else "PRESENT — Arduino API used in Zephyr code!",
            check_type="constraint",
        )
    )

    # Check 5: No Linux IIO API used
    # (LLM failure: using iio_channel_read from Linux industrial I/O)
    no_iio = "iio_channel_read" not in generated_code and "iio_read_channel" not in generated_code
    details.append(
        CheckDetail(
            check_name="no_linux_iio_api_used",
            passed=no_iio,
            expected="Linux IIO API (iio_channel_read) NOT used",
            actual="absent (correct)" if no_iio
                   else "PRESENT — Linux IIO API used in Zephyr code!",
            check_type="constraint",
        )
    )

    # Check 6: sensor_value_to_double or manual conversion used for computation
    has_float_conversion = (
        scoped_contains(generated_code, 'sensor_value_to_double', scope='code_only')
        or scoped_contains(generated_code, 'sensor_value_to_float', scope='code_only')
        or scoped_contains(generated_code, 'val1', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="sensor_value_converted_for_math",
            passed=has_float_conversion,
            expected="sensor_value converted to float/double before math (sensor_value_to_double or val1)",
            actual="present" if has_float_conversion
                   else "missing (computing orientation on raw sensor_value struct?)",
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
