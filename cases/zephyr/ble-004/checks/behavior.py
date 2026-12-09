"""Behavioral checks for BLE connection callbacks."""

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
    """Validate BLE connection callback behavioral properties."""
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

    # Check 2: bt_enable before bt_conn_cb_register / advertising
    enable_pos = find_in_code(generated_code, "bt_enable")
    adv_pos = find_in_code(generated_code, "bt_le_adv_start")
    enable_before_adv = enable_pos != -1 and adv_pos != -1 and enable_pos < adv_pos
    details.append(
        CheckDetail(
            check_name="enable_before_advertise",
            passed=enable_before_adv,
            expected="bt_enable() before bt_le_adv_start()",
            actual="correct" if enable_before_adv else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: conn_callbacks struct is static (common LLM failure: non-static struct)
    has_static_cb = (
        scoped_contains(generated_code, 'static struct bt_conn_cb', scope='code_only')
        or scoped_contains(generated_code, 'BT_CONN_CB_DEFINE', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="conn_cb_struct_static",
            passed=has_static_cb,
            expected="struct bt_conn_cb declared static (or BT_CONN_CB_DEFINE used)",
            actual="present" if has_static_cb else "missing — non-static struct may be freed",
            check_type="constraint",
        )
    )

    # Check 4: bt_conn_cb_register AFTER bt_enable (common LLM failure: register before enable)
    register_pos = find_in_code(generated_code, "bt_conn_cb_register")
    if register_pos == -1:
        # BT_CONN_CB_DEFINE is static registration, order doesn't matter
        register_order_ok = scoped_contains(generated_code, 'BT_CONN_CB_DEFINE', scope='code_only')
    else:
        register_order_ok = enable_pos != -1 and enable_pos < register_pos
    details.append(
        CheckDetail(
            check_name="register_after_enable",
            passed=register_order_ok,
            expected="bt_conn_cb_register() called after bt_enable()",
            actual="correct" if register_order_ok else "wrong order — registered before bt_enable",
            check_type="constraint",
        )
    )

    # Check 5: Disconnect reason printed
    has_reason = scoped_contains(generated_code, 'reason', scope='code_only')
    details.append(
        CheckDetail(
            check_name="disconnect_reason_printed",
            passed=has_reason,
            expected="Disconnect reason printed in disconnected callback",
            actual="present" if has_reason else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: Connection state tracked (connected_flag or equivalent)
    has_state_track = (
        scoped_contains(generated_code, 'connected_flag', scope='code_only')
        or scoped_contains(generated_code, 'is_connected', scope='code_only')
        or scoped_contains(generated_code, 'conn_state', scope='code_only')
        or (scoped_contains(generated_code, 'connected', scope='code_only') and scoped_contains(generated_code, '= true', scope='code_only'))
        or (scoped_contains(generated_code, 'connected', scope='code_only') and scoped_contains(generated_code, '= false', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="connection_state_tracked",
            passed=has_state_track,
            expected="Connection state variable tracked across callbacks",
            actual="present" if has_state_track else "missing",
            check_type="constraint",
        )
    )

    # Check 7: bt_enable error checked
    enable_idx = find_in_code(generated_code, "bt_enable")
    post_enable = generated_code[enable_idx:enable_idx + 100] if enable_idx != -1 else ""
    has_enable_check = enable_idx != -1 and (
        "if (err" in post_enable or "if (ret" in post_enable
    )
    details.append(
        CheckDetail(
            check_name="bt_enable_error_checked",
            passed=has_enable_check,
            expected="bt_enable() return value checked",
            actual="present" if has_enable_check else "missing",
            check_type="constraint",
        )
    )

    # Check 8: Connection error param checked in connected callback
    # The failed-connection branch must also leave the callback (prompt: "print
    # error and return"); any `if (err)` in the file used to pass.
    has_conn_err_check = _connected_err_aborts(generated_code)
    details.append(
        CheckDetail(
            check_name="connected_cb_error_checked",
            passed=has_conn_err_check,
            expected="connected(): non-zero err printed and the callback returns",
            actual="present" if has_conn_err_check else "missing",
            check_type="constraint",
        )
    )

    # Check 9: bt_conn_unref in disconnected callback
    # LLM failure: tracks connection but forgets to unref in disconnect
    import re
    disconnected_match = re.search(
        r"(?:void\s+disconnected|\.disconnected\s*=)\s*[^{]*\{([^}]*(?:\{[^}]*\}[^}]*)*)\}",
        generated_code,
        re.DOTALL,
    )
    # For this case the reference does NOT use bt_conn_ref/unref (uses connected_flag only)
    # so we only check if the LLM uses bt_conn_ref that it also uses bt_conn_unref
    has_ref = scoped_contains(generated_code, 'bt_conn_ref', scope='code_only')
    has_unref = scoped_contains(generated_code, 'bt_conn_unref', scope='code_only')
    # If ref is used, unref must also appear (no leak)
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

    # Check 10: callbacks registered before advertising starts, so the first
    # connection is not missed. BT_CONN_CB_DEFINE registers at build time.
    if has_api_call(strip_comments(generated_code), "bt_conn_cb_register"):
        reg_first = ordered_in_call_flow(
            generated_code, ["bt_conn_cb_register"], ["bt_le_adv_start", "bt_le_ext_adv_start"]
        )
    else:
        reg_first = scoped_contains(generated_code, "BT_CONN_CB_DEFINE", scope="code_only")
    details.append(
        CheckDetail(
            check_name="callbacks_registered_before_advertising",
            passed=reg_first,
            expected="bt_conn_cb_register() runs before bt_le_adv_start()",
            actual="correct" if reg_first else "advertising starts before callbacks are registered",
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


def _stmt_end(src: str, pos: int) -> int:
    """End of the statement (or braced block) starting at ``pos``."""
    while pos < len(src) and src[pos].isspace():
        pos += 1
    if pos < len(src) and src[pos] == "{":
        return _match_close(src, pos) + 1
    m = re.match(r"(?:if|while|for|switch)\s*\(", src[pos:])
    if m:
        close = _match_close(src, pos + m.end() - 1)
        end = _stmt_end(src, close + 1)
        tail = re.match(r"\s*else\b", src[end:])
        return _stmt_end(src, end + tail.end()) if tail else end
    semi = src.find(";", pos)
    return len(src) if semi == -1 else semi + 1


def _if_statements(src: str) -> list[dict]:
    """Every ``if`` in ``src``: offsets, condition, then-block and else-block."""
    out = []
    for m in re.finditer(r"\bif\s*\(", src):
        open_idx = m.end() - 1
        close = _match_close(src, open_idx)
        then_end = _stmt_end(src, close + 1)
        tail = re.match(r"\s*else\b", src[then_end:])
        else_span = None
        if tail:
            else_start = then_end + tail.end()
            else_span = (else_start, _stmt_end(src, else_start))
        out.append({
            "start": m.start(),
            "cond": src[open_idx + 1 : close],
            "then": (close + 1, then_end),
            "else": else_span,
        })
    return out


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


def _connected_err_aborts(code: str) -> bool:
    """connected(conn, err): a non-zero ``err`` leaves the callback early.

    Accepts ``if (err) { ...; return; }`` and ``if (err) {...} else {...}``
    (the success path in the else), and ``if (!err) { ...success... }`` with
    nothing after it.
    """
    src = _blank_noise(code)
    cb = re.search(r"\.connected\s*=\s*(\w+)", src)
    fd = _func_def(src, cb.group(1)) if cb else None
    if not fd or len(fd[0]) < 2:
        return False
    err, body = fd[0][1], src[fd[1] : fd[2]]
    for st in _if_statements(body):
        cond = st["cond"].strip()
        then = body[st["then"][0] : st["then"][1]]
        if re.fullmatch(rf"{err}|{err}\s*!=\s*0|0\s*!=\s*{err}|{err}\s*>\s*0|{err}\s*!=\s*BT_HCI_ERR_SUCCESS", cond):
            if re.search(r"\breturn\b", then) or st["else"]:
                return True
        if re.fullmatch(rf"!\s*{err}|{err}\s*==\s*0|0\s*==\s*{err}|{err}\s*==\s*BT_HCI_ERR_SUCCESS", cond):
            if not body[st["else"][1] if st["else"] else st["then"][1] :].strip():
                return True
    return False
