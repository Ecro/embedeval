"""Behavioral checks for BLE pairing with security."""

import re

from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import has_api_call
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments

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
    """Validate BLE pairing/security behavioral properties."""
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

    # Check 2: bt_enable before auth callbacks and advertising.
    # Followed through the call flow: a disconnected() callback that restarts
    # advertising sits above main() and inverted a whole-file offset test.
    enable_before_auth = ordered_in_call_flow(
        generated_code, ["bt_enable"], ["bt_conn_auth_cb_register"]
    )
    details.append(
        CheckDetail(
            check_name="enable_before_auth_register",
            passed=enable_before_auth,
            expected="bt_enable() called before bt_conn_auth_cb_register()",
            actual="correct" if enable_before_auth else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: Auth callbacks registered BEFORE advertising starts (critical ordering)
    auth_before_adv = ordered_in_call_flow(
        generated_code, ["bt_conn_auth_cb_register"], ["bt_le_adv_start"]
    )
    details.append(
        CheckDetail(
            check_name="auth_cb_before_advertising",
            passed=auth_before_adv,
            expected="bt_conn_auth_cb_register() called before bt_le_adv_start()",
            actual="correct" if auth_before_adv else "wrong order — pairing may fail if client connects immediately",
            check_type="constraint",
        )
    )

    # Check 4: Security level L3 or higher (MITM required)
    has_l3_or_higher = (
        scoped_contains(generated_code, 'BT_SECURITY_L3', scope='code_only')
        or scoped_contains(generated_code, 'BT_SECURITY_L4', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="mitm_security_level",
            passed=has_l3_or_higher,
            expected="BT_SECURITY_L3 or BT_SECURITY_L4 for MITM protection",
            actual="present" if has_l3_or_higher else "missing — lower level lacks MITM",
            check_type="exact_match",
        )
    )

    # Check 5: passkey_display callback prints passkey
    has_passkey_print = (
        scoped_contains(generated_code, 'passkey_display', scope='code_only')
        and scoped_contains(generated_code, 'printk', scope='code_only')
        and scoped_contains(generated_code, 'passkey', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="passkey_displayed",
            passed=has_passkey_print,
            expected="passkey_display callback prints passkey value",
            actual="present" if has_passkey_print else "missing — user cannot see passkey",
            check_type="constraint",
        )
    )

    # Check 6: bt_conn_set_security called in connected callback (not in main)
    connected_idx = find_in_code(generated_code, "void connected")
    if connected_idx == -1:
        connected_idx = find_in_code(generated_code, ".connected")
    set_sec_idx = find_in_code(generated_code, "bt_conn_set_security")
    security_in_connected = (
        set_sec_idx != -1
        and connected_idx != -1
        and set_sec_idx > connected_idx
    )
    details.append(
        CheckDetail(
            check_name="security_set_in_connected_cb",
            passed=security_in_connected,
            expected="bt_conn_set_security() called inside connected callback",
            actual="present" if security_in_connected else "missing or called in wrong scope",
            check_type="constraint",
        )
    )

    # Check 7: pairing_complete and pairing_failed callbacks defined
    has_complete = scoped_contains(generated_code, 'pairing_complete', scope='code_only')
    has_failed = scoped_contains(generated_code, 'pairing_failed', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pairing_result_callbacks",
            passed=has_complete and has_failed,
            expected="Both pairing_complete and pairing_failed callbacks defined",
            actual=f"complete={has_complete}, failed={has_failed}",
            check_type="constraint",
        )
    )

    # Check 8: bt_conn_unref in disconnected callback if bt_conn_ref is used
    has_ref = scoped_contains(generated_code, 'bt_conn_ref', scope='code_only')
    has_unref = scoped_contains(generated_code, 'bt_conn_unref', scope='code_only')
    no_ref_leak = (not has_ref) or (has_ref and has_unref)
    details.append(
        CheckDetail(
            check_name="no_conn_ref_leak",
            passed=no_ref_leak,
            expected="If bt_conn_ref() used, bt_conn_unref() must also be called",
            actual="no leak" if no_ref_leak else "bt_conn_ref() without bt_conn_unref() — ref leak",
            check_type="constraint",
        )
    )

    # Check 9: bt_enable error checked (strict)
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

    # Check 10: "Check all return values" — the auth registrations and the
    # security request are tested too, not only bt_enable().
    reg_checked = _result_checked(generated_code, "bt_conn_auth_cb_register") and (
        not has_api_call(strip_comments(generated_code), "bt_conn_auth_info_cb_register")
        or _result_checked(generated_code, "bt_conn_auth_info_cb_register")
    )
    details.append(
        CheckDetail(
            check_name="auth_registration_checked",
            passed=reg_checked,
            expected="bt_conn_auth_cb_register()/bt_conn_auth_info_cb_register() results tested",
            actual="present" if reg_checked else "registration failure ignored",
            check_type="constraint",
        )
    )
    sec_checked = _result_checked(generated_code, "bt_conn_set_security")
    details.append(
        CheckDetail(
            check_name="set_security_result_checked",
            passed=sec_checked,
            expected="bt_conn_set_security() result tested",
            actual="present" if sec_checked else "security request failure ignored",
            check_type="constraint",
        )
    )

    # Check 11: passkey_display wired into the auth callbacks. Without it the
    # IO capability drops to no-display and pairing falls back to Just Works
    # (no MITM), whatever security level is requested.
    blanked = _blank_noise(generated_code)
    display_cb = bool(re.search(r"\.passkey_display\s*=\s*(?!NULL\b)\w+", blanked))
    details.append(
        CheckDetail(
            check_name="passkey_display_cb_assigned",
            passed=display_cb,
            expected="bt_conn_auth_cb has .passkey_display assigned (MITM-capable IO)",
            actual="present" if display_cb else "missing — pairing cannot use passkey (no MITM)",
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
