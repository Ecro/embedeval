"""Behavioral checks for custom sensor driver registration."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments


# --- safety rules (seeded-bug audit 2026-12, round 2): registration pointers ---

# Position of the data and config pointers in each device registration macro
_REG_MACROS = {
    "SENSOR_DEVICE_DT_INST_DEFINE": (3, 4),
    "SENSOR_DEVICE_DT_DEFINE": (3, 4),
    "DEVICE_DT_INST_DEFINE": (3, 4),
    "DEVICE_DT_DEFINE": (3, 4),
    "DEVICE_DEFINE": (4, 5),
}


def _reg_args(code: str, open_paren: int) -> list[str]:
    args, depth, cur = [], 0, open_paren + 1
    for i in range(open_paren, len(code)):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
            if depth == 0:
                args.append(code[cur:i].strip())
                return args
        elif code[i] == "," and depth == 1:
            args.append(code[cur:i].strip())
            cur = i + 1
    return args


def null_registration_pointers(code: str, field: str) -> list[str]:
    """Registration macros that pass NULL for ``field`` ("data" or "config").

    Judged only when the driver dereferences ``->field``: the device's data
    and config pointers are exactly what the registration macro passed, so a
    NULL there makes every ``dev->field`` access a NULL dereference.
    """
    b = re.sub(r"\\\n", " ", blank_comments(code))
    if not re.search(rf"->\s*{field}\b", b):
        return []
    slot = 0 if field == "data" else 1
    bad = []
    for name, positions in _REG_MACROS.items():
        for m in re.finditer(rf"\b{name}\s*\(", b):
            args = _reg_args(b, m.end() - 1)
            pos = positions[slot]
            if len(args) > pos and re.fullmatch(
                r"\(*\s*(?:NULL|0|\(\s*void\s*\*\s*\)\s*0)\s*\)*", args[pos]
            ):
                bad.append(f"{name}: {field} = {args[pos]}")
    return bad


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate custom sensor driver behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: sample_fetch and channel_get wired into api struct
    # (LLM failure: defining functions but not assigning them in the api struct)
    has_fetch_wired = bool(re.search(r'\.sample_fetch\s*=\s*\w+', generated_code))
    has_get_wired = bool(re.search(r'\.channel_get\s*=\s*\w+', generated_code))
    details.append(
        CheckDetail(
            check_name="api_struct_populated",
            passed=has_fetch_wired and has_get_wired,
            expected="sample_fetch and channel_get assigned in sensor_driver_api struct",
            actual=f"fetch_wired={has_fetch_wired}, get_wired={has_get_wired}" if not (has_fetch_wired and has_get_wired) else "correct",
            check_type="constraint",
        )
    )

    # Check 2: channel_get handles unsupported channels with -ENOTSUP
    # (LLM failure: returning 0 for all channels, no error for unsupported)
    has_enotsup = scoped_contains(generated_code, 'ENOTSUP', scope='code_only')
    details.append(
        CheckDetail(
            check_name="unsupported_channel_returns_enotsup",
            passed=has_enotsup,
            expected="-ENOTSUP returned for unsupported sensor channels",
            actual="present" if has_enotsup else "missing (silently ignoring unsupported channels)",
            check_type="constraint",
        )
    )

    # Check 3: data->last_sample or similar field read in channel_get
    # (LLM failure: channel_get that ignores the fetched data)
    has_data_read = (
        scoped_contains(generated_code, 'last_sample', scope='code_only') or
        scoped_contains(generated_code, 'data->', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="channel_get_reads_data",
            passed=has_data_read,
            expected="channel_get reads from driver data struct (e.g., data->last_sample)",
            actual="present" if has_data_read else "missing (returning hardcoded value without fetched data)",
            check_type="constraint",
        )
    )

    # Check 4: sample_fetch writes to driver data struct
    # (LLM failure: sample_fetch that returns 0 without storing anything)
    has_data_write = (
        scoped_contains(generated_code, 'last_sample', scope='code_only') and
        scoped_contains(generated_code, '=', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="sample_fetch_stores_data",
            passed=has_data_write,
            expected="sample_fetch stores sample into driver data struct",
            actual="present" if has_data_write else "missing (fetch does not store data)",
            check_type="constraint",
        )
    )

    # Check 5: Init function returns 0
    has_init_return_zero = (
        scoped_contains(generated_code, 'my_sensor_init', scope='code_only') and
        scoped_contains(generated_code, 'return 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="init_returns_zero",
            passed=has_init_return_zero,
            expected="Init function returns 0 on success",
            actual="present" if has_init_return_zero else "missing",
            check_type="constraint",
        )
    )

    # Check 6: val->val1 set in channel_get (correct sensor_value population)
    # (LLM failure: setting val = data->sample directly without val->val1)
    has_val1 = scoped_contains(generated_code, 'val->val1', scope='code_only') or scoped_contains(generated_code, 'val1', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sensor_value_val1_set",
            passed=has_val1,
            expected="val->val1 set in channel_get to populate sensor_value",
            actual="present" if has_val1 else "missing (not properly populating sensor_value)",
            check_type="constraint",
        )
    )

    # Safety rule: the registration must hand the device its data struct;
    # the driver reads dev->data, so a NULL here is a NULL dereference.
    null_data = null_registration_pointers(generated_code, "data")
    details.append(
        CheckDetail(
            check_name="registration_passes_data_pointer",
            passed=not null_data,
            expected="SENSOR_DEVICE_DT_INST_DEFINE passes the per-instance data struct (not NULL)",
            actual="ok" if not null_data else f"NULL data: {null_data}",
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
