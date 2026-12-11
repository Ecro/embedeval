"""Behavioral checks for BLE peripheral with notifications."""

import re

from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import function_bodies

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
    """Validate BLE notify peripheral behavioral properties."""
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

    # Check 2: bt_enable before bt_le_adv_start, in call order (a restart
    # helper defined above main() must not invert a whole-file offset)
    enable_first = ordered_in_call_flow(
        generated_code, ["bt_enable"], ["bt_le_adv_start"]
    )
    details.append(
        CheckDetail(
            check_name="enable_before_advertise",
            passed=enable_first,
            expected="bt_enable() before bt_le_adv_start()",
            actual="correct" if enable_first else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: CCC descriptor present — required for client to enable notifications
    has_ccc = scoped_contains(generated_code, 'BT_GATT_CCC', scope='code_only')
    details.append(
        CheckDetail(
            check_name="ccc_descriptor_present",
            passed=has_ccc,
            expected="BT_GATT_CCC descriptor in service definition",
            actual="present" if has_ccc else "missing — client cannot subscribe to notifications",
            check_type="exact_match",
        )
    )

    # Check 4: BT_GATT_CHRC_NOTIFY flag set (common LLM failure: missing notify flag)
    has_notify_flag = scoped_contains(generated_code, 'BT_GATT_CHRC_NOTIFY', scope='code_only')
    details.append(
        CheckDetail(
            check_name="notify_chrc_flag",
            passed=has_notify_flag,
            expected="BT_GATT_CHRC_NOTIFY flag on characteristic",
            actual="present" if has_notify_flag else "missing — characteristic not notifiable",
            check_type="exact_match",
        )
    )

    # Check 5: bt_gatt_notify called only when a connection exists. The test may
    # sit anywhere earlier in the notifying function (`if (conn == NULL)
    # continue;`, a ref taken under a lock) or in the caller of a notify helper.
    has_conn_guard = _notify_guarded(generated_code)
    details.append(
        CheckDetail(
            check_name="notify_guarded_by_connection",
            passed=has_conn_guard,
            expected="bt_gatt_notify() called only when connection is active",
            actual="present" if has_conn_guard else "missing — may notify without connected client",
            check_type="constraint",
        )
    )

    # Check 6: Connection reference managed (bt_conn_ref / bt_conn_unref)
    has_ref = scoped_contains(generated_code, 'bt_conn_ref', scope='code_only')
    has_unref = scoped_contains(generated_code, 'bt_conn_unref', scope='code_only')
    details.append(
        CheckDetail(
            check_name="conn_reference_managed",
            passed=has_ref and has_unref,
            expected="bt_conn_ref() and bt_conn_unref() both called",
            actual=f"ref={has_ref}, unref={has_unref}",
            check_type="constraint",
        )
    )

    # Check 7: bt_conn_unref in disconnected callback specifically
    # LLM failure: bt_conn_unref present but called in wrong place (e.g. only in main)
    unref_in_disconnected = _unref_in_disconnected(generated_code)
    details.append(
        CheckDetail(
            check_name="conn_unref_in_disconnected_cb",
            passed=unref_in_disconnected,
            expected="bt_conn_unref() called inside disconnected callback",
            actual="present" if unref_in_disconnected else "missing — connection ref leaked",
            check_type="constraint",
        )
    )

    # Check 8: Notify return value checked
    # The notify result itself must be tested (any `if (err` in the file passed).
    has_notify_check = _results_checked(
        generated_code, ["bt_gatt_notify", "bt_gatt_notify_cb", "bt_gatt_notify_uuid"]
    )
    details.append(
        CheckDetail(
            check_name="notify_return_checked",
            passed=has_notify_check,
            expected="bt_gatt_notify() return value checked",
            actual="present" if has_notify_check else "missing",
            check_type="constraint",
        )
    )

    # Check 9: bt_enable() return value tested (prompt: "check return value")
    enable_checked = _result_checked(generated_code, "bt_enable")
    details.append(
        CheckDetail(
            check_name="bt_enable_error_checked",
            passed=enable_checked,
            expected="bt_enable() return value tested",
            actual="present" if enable_checked else "missing — bt_enable() failure ignored",
            check_type="constraint",
        )
    )

    # Check 10: disconnected() clears current_conn after releasing it
    cleared = _conn_cleared_on_disconnect(generated_code)
    details.append(
        CheckDetail(
            check_name="current_conn_cleared_on_disconnect",
            passed=cleared,
            expected="disconnected callback sets the tracked bt_conn pointer to NULL",
            actual="present" if cleared else "missing — dangling connection pointer after unref",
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


def _match_close(src: str, open_idx: int) -> int:
    """Index of the bracket closing the one at ``open_idx`` (or len(src))."""
    pairs = {"(": ")", "{": "}", "[": "]"}
    opener, closer = src[open_idx], pairs[src[open_idx]]
    depth = 0
    for i in range(open_idx, len(src)):
        if src[i] == opener:
            depth += 1
        elif src[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return len(src)


def _func_def(src: str, name: str) -> tuple[list[str], int, int] | None:
    """``(param_names, body_start, body_end)`` of function ``name``'s definition."""
    for m in re.finditer(rf"\b{re.escape(name)}\s*\(", src):
        close = _match_close(src, m.end() - 1)
        after = re.match(r"\s*\{", src[close + 1 :])
        if not after:
            continue
        before = src[: m.start()].rstrip()
        if not re.search(r"[\w\*]$", before) or re.search(r"\b(?:return|else)$", before):
            continue
        params = [
            (re.findall(r"\w+", p) or [""])[-1]
            for p in src[m.end() : close].split(",")
        ]
        body_open = close + 1 + after.end() - 1
        return params, body_open + 1, _match_close(src, body_open)
    return None


def _conn_cleared_on_disconnect(code: str) -> bool:
    """The disconnected callback NULLs the file-scope bt_conn pointer it releases."""
    src = _blank_noise(code)
    cb = re.search(r"\.disconnected\s*=\s*(\w+)", src)
    fd = _func_def(src, cb.group(1)) if cb else None
    if not fd:
        return False
    body = src[fd[1] : fd[2]]
    globals_ = re.findall(r"^(?:static\s+)?struct\s+bt_conn\s*\*\s*(\w+)", src, re.M)
    return any(re.search(rf"\b{g}\s*=\s*NULL\b", body) for g in globals_)


def _disconnected_body(code: str) -> str | None:
    """Body of the function registered as ``.disconnected`` (comments blanked).

    Falls back to a function literally named ``disconnected`` when no
    ``struct bt_conn_cb`` designator names one.
    """
    src = _blank_noise(code)
    cb = re.search(r"\.disconnected\s*=\s*&?\s*(\w+)", src)
    fd = _func_def(src, cb.group(1) if cb else "disconnected")
    return src[fd[1] : fd[2]] if fd else None


def _unref_in_disconnected(code: str) -> bool:
    """The disconnected callback itself calls bt_conn_unref()."""
    body = _disconnected_body(code)
    return body is not None and re.search(r"\bbt_conn_unref\s*\(", body) is not None


def _results_checked(code: str, apis: list[str]) -> bool:
    """At least one of ``apis`` is called, and every call of each is tested."""
    called = [a for a in apis if re.search(rf"\b{a}\s*\(", _blank_noise(code))]
    return bool(called) and all(_result_checked(code, a) for a in called)


_CONN_TEST = re.compile(
    r"\b(?:if|while)\s*\([^;{]*?\b\w*conn(?:ected|ection)?\b(?!\s*\()"
    r"|\bbt_gatt_is_subscribed\s*\("
)


def _notify_guarded(code: str) -> bool:
    """True when every bt_gatt_notify() call is preceded, in its function or
    in a caller just before the call to that function, by a test on a
    connection pointer/flag (or by bt_gatt_is_subscribed())."""
    src = _blank_noise(code)
    bodies = function_bodies(src)
    sites = [
        (name, body[: m.start()])
        for name, body in bodies
        for m in re.finditer(r"\bbt_gatt_notify\s*\(", body)
    ]
    if not sites:
        return False
    for name, before in sites:
        if _CONN_TEST.search(before):
            continue
        callers = [
            body[: m.start()]
            for _n, body in bodies
            for m in re.finditer(rf"\b{re.escape(name)}\s*\(", body)
        ]
        if not callers or not all(_CONN_TEST.search(c) for c in callers):
            return False
    return True
