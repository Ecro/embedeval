"""Behavioral checks for BLE observer (scan)."""

import re

from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code

_BLE_HALLUCINATED_APIS = [
    "BLEDevice.connect",
    "BLEDevice.init",
    "gap_connect(",
    "ble_gap_connect(",
    "esp_ble_gap_",
    "esp_bt_",
    "nimble_port_",
]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate BLE scanner behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: No cross-platform BLE API hallucinations
    cross_platform_hits = check_no_cross_platform_apis(
        generated_code, skip_platforms=["POSIX", "Linux_Userspace"]
    )
    ble_hallucinations = [
        api for api in _BLE_HALLUCINATED_APIS if api in generated_code
    ]
    no_wrong_apis = not cross_platform_hits and not ble_hallucinations
    details.append(
        CheckDetail(
            check_name="no_cross_platform_ble_apis",
            passed=no_wrong_apis,
            expected="Only Zephyr BLE APIs; no Arduino/NimBLE/ESP-IDF APIs",
            actual=(
                "clean"
                if no_wrong_apis
                else f"found: {[x[0] for x in cross_platform_hits] + ble_hallucinations}"
            ),
            check_type="hallucination",
        )
    )

    # Check 2: bt_enable before bt_le_scan_start (common LLM failure: scan without init)
    enable_pos = find_in_code(generated_code, "bt_enable")
    scan_pos = find_in_code(generated_code, "bt_le_scan_start")
    order_ok = enable_pos != -1 and scan_pos != -1 and enable_pos < scan_pos
    details.append(
        CheckDetail(
            check_name="enable_before_scan",
            passed=order_ok,
            expected="bt_enable() called before bt_le_scan_start()",
            actual="correct" if order_ok else "wrong order — scan before bt_enable",
            check_type="constraint",
        )
    )

    # Check 3: Scan callback is non-NULL (not passing NULL as callback)
    has_callback_arg = (
        scoped_contains(generated_code, 'bt_le_scan_start', scope='code_only')
        and "NULL" not in generated_code[
            find_in_code(generated_code, "bt_le_scan_start"):
            find_in_code(generated_code, "bt_le_scan_start") + 60
        ]
    )
    details.append(
        CheckDetail(
            check_name="scan_callback_not_null",
            passed=has_callback_arg,
            expected="Non-NULL callback passed to bt_le_scan_start()",
            actual="present" if has_callback_arg else "NULL callback — no device reports",
            check_type="constraint",
        )
    )

    # Check 4: Scan params struct used (not NULL params)
    has_params = scoped_contains(generated_code, 'bt_le_scan_param', scope='code_only')
    details.append(
        CheckDetail(
            check_name="scan_params_struct_used",
            passed=has_params,
            expected="struct bt_le_scan_param used for scan configuration",
            actual="present" if has_params else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: bt_enable error checked (strict: must check return near call site)
    # The result itself must be tested: a window after the call also matched
    # the next call's `if (err)` when bt_enable() was called bare.
    has_enable_check = _result_checked(generated_code, "bt_enable")
    details.append(
        CheckDetail(
            check_name="bt_enable_error_checked",
            passed=has_enable_check,
            expected="bt_enable() return value checked for error",
            actual="present" if has_enable_check else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Scan start error checked
    scan_idx = find_in_code(generated_code, "bt_le_scan_start")
    post_scan = generated_code[scan_idx:scan_idx + 100] if scan_idx != -1 else ""
    has_scan_check = scan_idx != -1 and (
        "if (err" in post_scan or "if (ret" in post_scan or "if (err)" in post_scan
        or "< 0" in post_scan
    )
    details.append(
        CheckDetail(
            check_name="scan_start_error_checked",
            passed=has_scan_check,
            expected="bt_le_scan_start() return value checked",
            actual="present" if has_scan_check else "missing",
            check_type="constraint",
        )
    )

    # Check 7: RSSI printed in callback
    has_rssi = "rssi" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="rssi_printed",
            passed=has_rssi,
            expected="RSSI value printed in scan callback",
            actual="present" if has_rssi else "missing",
            check_type="exact_match",
        )
    )

    # Check 8: Scan type is passive or active (not invalid/omitted)
    # LLM failure: omits scan type or uses a raw integer instead of the constant
    has_scan_type = (
        scoped_contains(generated_code, 'BT_LE_SCAN_TYPE_PASSIVE', scope='code_only')
        or scoped_contains(generated_code, 'BT_LE_SCAN_TYPE_ACTIVE', scope='code_only')
        or scoped_contains(generated_code, 'BT_LE_SCAN_ACTIVE', scope='code_only')
        or scoped_contains(generated_code, 'BT_LE_SCAN_PASSIVE', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="scan_type_specified",
            passed=has_scan_type,
            expected="Scan type explicitly set (BT_LE_SCAN_TYPE_PASSIVE or _ACTIVE)",
            actual="present" if has_scan_type else "missing — scan type not specified",
            check_type="constraint",
        )
    )

    return details


def _blank_noise(code: str) -> str:
    """Blank comments and string-literal contents, keeping every offset."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code
    )


def _in_test(prefix: str) -> bool:
    """True when the statement text before a call puts it in a test.

    Inside the parentheses of if/while/switch, after ``return``, or as an
    operand of ``?:``/``&&``/``||``/assert.
    """
    if re.search(r"\breturn\b|\?|&&|\|\||\b(?:__ASSERT\w*|assert)\s*\(", prefix):
        return True
    for kw in re.finditer(r"\b(?:if|while|switch)\s*\(", prefix):
        tail = prefix[kw.end() - 1 :]
        if tail.count("(") > tail.count(")"):
            return True
    return False


def _stmt_prefix(src: str, pos: int) -> str:
    """Text of the current statement before ``pos``."""
    start = max(src.rfind(";", 0, pos), src.rfind("{", 0, pos), src.rfind("}", 0, pos))
    return src[start + 1 : pos]


def _result_checked(code: str, api: str) -> bool:
    """True when every call of ``api`` has its return value tested or returned.

    Accepts ``if (api(...))``, ``if ((err = api(...)) < 0)``, ``return api(...)``
    and ``x = api(...);`` whose next read of ``x`` is a test (if/while/switch/
    return/?:/assert). A bare call, a ``(void)`` cast, or a result variable that
    is overwritten before being tested is unchecked.
    """
    src = _blank_noise(code)
    sites = list(re.finditer(rf"\b{re.escape(api)}\s*\(", src))
    if not sites:
        return False
    for site in sites:
        prefix = _stmt_prefix(src, site.start())
        if _in_test(prefix):
            continue
        assign = re.search(r"(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?$", prefix)
        if not assign:
            return False
        var = assign.group(1)
        end = src.find(";", site.end())
        if end == -1:
            return False
        use = re.search(rf"\b{re.escape(var)}\b", src[end:])
        if not use:
            return False
        upos = end + use.start()
        if re.match(rf"{re.escape(var)}\s*=(?!=)", src[upos:]):
            return False
        if not _in_test(_stmt_prefix(src, upos)):
            return False
    return True
