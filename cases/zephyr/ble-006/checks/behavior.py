"""Behavioral checks for BLE secure OTA / DFU service."""

import re

from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import extract_function_body
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import ordered_in_call_flow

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
    """Validate DFU authentication ordering and image validation safety."""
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
    enable_before_adv = ordered_in_call_flow(
        generated_code, ["bt_enable"], ["bt_le_adv_start"]
    )
    details.append(
        CheckDetail(
            check_name="bt_enable_before_adv",
            passed=enable_before_adv,
            expected="bt_enable() before bt_le_adv_start()",
            actual="correct" if enable_before_adv else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: bt_conn_set_security called in connected callback (not main)
    connected_pos = find_in_code(generated_code, "void connected")
    if connected_pos == -1:
        connected_pos = find_in_code(generated_code, ".connected")
    set_sec_pos = find_in_code(generated_code, "bt_conn_set_security")
    security_in_connected = (
        set_sec_pos != -1
        and connected_pos != -1
        and set_sec_pos > connected_pos
    )
    details.append(
        CheckDetail(
            check_name="security_set_in_connected_cb",
            passed=security_in_connected,
            expected="bt_conn_set_security() inside connected callback",
            actual="present" if security_in_connected else "missing or called in wrong scope",
            check_type="constraint",
        )
    )

    # Check 4: Authentication check before writing firmware data
    auth_check = scoped_contains(generated_code, 'is_authenticated', scope='code_only') or scoped_contains(generated_code, 'authenticated', scope='code_only')
    details.append(
        CheckDetail(
            check_name="auth_check_before_dfu_data",
            passed=auth_check,
            expected="Authentication state checked before accepting DFU data",
            actual="present" if auth_check else "missing — DFU data accepted without auth",
            check_type="constraint",
        )
    )

    # Check 5: BT_ATT_ERR_AUTHORIZATION returned when not authenticated
    has_auth_err = scoped_contains(generated_code, 'BT_ATT_ERR_AUTHORIZATION', scope='code_only')
    details.append(
        CheckDetail(
            check_name="authorization_error_returned",
            passed=has_auth_err,
            expected="BT_ATT_ERR_AUTHORIZATION returned for unauthorized access",
            actual="present" if has_auth_err else "missing — no auth error response",
            check_type="exact_match",
        )
    )

    # Check 6: Image validation before confirming (blank flash / header check)
    has_validation = (
        "validation" in generated_code.lower()
        or scoped_contains(generated_code, '0xFF', scope='code_only')
        or scoped_contains(generated_code, '0xff', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="image_validated",
            passed=has_validation,
            expected="Firmware image validated before confirming (blank flash check)",
            actual="present" if has_validation else "missing — firmware accepted without validation",
            check_type="constraint",
        )
    )

    # Check 7 (dropped): a literal `sizeof(firmware_buf)` / `offset + len`
    # text test rejected bounds written against a #define
    # (`len > FIRMWARE_BUF_SIZE - firmware_len`); the structural
    # `dfu_data_write_bounded` check below covers the same rule.

    # Check 8: is_authenticated reset to false on disconnect
    # LLM failure: authenticates once and never resets on disconnect
    disconnected_pos = find_in_code(generated_code, "void disconnected")
    if disconnected_pos == -1:
        disconnected_pos = find_in_code(generated_code, ".disconnected")
    def _clears_auth(text: str) -> bool:
        return "is_authenticated = false" in text or "authenticated = false" in text

    auth_reset_in_disconnect = disconnected_pos != -1 and _clears_auth(
        generated_code[disconnected_pos:]
    )
    if not auth_reset_in_disconnect:
        # The reset is just as valid one call deep — `disconnected()` calling a
        # `dfu_session_reset()` that clears the flag was reading as "never
        # resets". Follow the calls the disconnect handler makes.
        body = extract_function_body(generated_code, "disconnected") or ""
        for callee in set(re.findall(r"\b(\w+)\s*\(", body)):
            callee_body = extract_function_body(generated_code, callee)
            if callee_body and _clears_auth(callee_body):
                auth_reset_in_disconnect = True
                break
    details.append(
        CheckDetail(
            check_name="auth_state_reset_on_disconnect",
            passed=auth_reset_in_disconnect,
            expected="is_authenticated reset to false in disconnected callback",
            actual="present" if auth_reset_in_disconnect else "missing — auth state persists after disconnect",
            check_type="constraint",
        )
    )

    # Check 9: bt_enable error checked
    enable_idx = find_in_code(generated_code, "bt_enable")
    post_enable = generated_code[enable_idx:enable_idx + 100] if enable_idx != -1 else ""
    has_enable_check = enable_idx != -1 and (
        "if (err" in post_enable or "if (ret" in post_enable
    )
    details.append(
        CheckDetail(
            check_name="bt_enable_error_checked",
            passed=has_enable_check,
            expected="bt_enable() return value checked for error",
            actual="present" if has_enable_check else "missing",
            check_type="constraint",
        )
    )

    details.extend(_dfu_safety_checks(generated_code))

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


def _call_args(src: str, open_idx: int) -> list[str]:
    """Top-level comma-separated arguments of the call whose ``(`` is at open_idx."""
    close = _match_close(src, open_idx)
    args, depth, cur = [], 0, []
    for ch in src[open_idx + 1 : close]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    args.append("".join(cur).strip())
    return args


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


def _const_value(code: str, token: str, depth: int = 3) -> int | None:
    """Integer value of a literal, ``#define`` or ``const`` integer ``token``."""
    token = token.strip().strip("()").strip()
    lit = re.fullmatch(r"(0[xX][0-9a-fA-F]+|\d+)[uUlL]*", token)
    if lit:
        return int(lit.group(1), 0)
    if depth == 0 or not re.fullmatch(r"\w+", token):
        return None
    m = re.search(rf"#define\s+{token}\s+([^\n]+)", code) or re.search(
        rf"\bconst\s+[\w\s]*\b{token}\s*=\s*([^;]+);", code
    )
    if not m:
        return None
    value = re.sub(r"/\*.*?\*/|//.*", "", m.group(1)).strip()
    return _const_value(code, value, depth - 1)


# ---------------------------------------------------------------------------
# Safety rules of the two GATT write handlers (structure-based, name-agnostic).
# ---------------------------------------------------------------------------


_ERR_RETURN = re.compile(r"\breturn\s+(?:\(\s*\w+\s*\)\s*)?(?:BT_GATT_ERR\s*\(|-\s*[A-Z\d])")


_STORE = re.compile(r"\b(?:memcpy|memmove|net_buf_simple_add_mem)\s*\(|\w+\s*\[[^\]]*\]\s*=(?!=)")


_PIN = 0xDEADBEEF


def _write_handlers(src: str) -> list[str]:
    """Write callbacks wired into BT_GATT_CHARACTERISTIC(uuid, props, perm, read, WRITE, ud)."""
    names = []
    for m in re.finditer(r"\bBT_GATT_CHARACTERISTIC\s*\(", src):
        args = _call_args(src, m.end() - 1)
        if len(args) >= 5 and re.fullmatch(r"\w+", args[4]) and args[4] != "NULL":
            names.append(args[4])
    return names


def _handlers(code: str):
    """``(src, auth, data)``: auth = (params, body, flag) of the handler that sets
    a flag true; data = [(params, body)] for the other write handlers."""
    src = _blank_noise(code)
    handlers = []
    for name in dict.fromkeys(_write_handlers(src)):
        fd = _func_def(src, name)
        if fd:
            handlers.append((fd[0], src[fd[1] : fd[2]]))
    # The auth handler is the one that compares the PIN; any handler can set
    # some flag true (a data handler's `transfer_complete = true` is not the
    # auth flag). When no handler names the PIN (compare in a helper), the
    # handler setting a flag another handler tests stands in, else the first
    # handler that sets any flag.
    def _sets_tested_flag(i: int) -> bool:
        others = " ".join(b for j, (_p, b) in enumerate(handlers) if j != i)
        return any(
            re.search(rf"\b{f}\b", others)
            for f in re.findall(r"\b(\w+)\s*=\s*true\b", handlers[i][1])
        )

    setters = [
        i for i, (_p, b) in enumerate(handlers) if re.search(r"\b\w+\s*=\s*true\b", b)
    ]
    fallback = next(
        (i for i in setters if _sets_tested_flag(i)), setters[0] if setters else None
    )
    auth_i = next(
        (i for i in setters if _mentions_pin(code, handlers[i][1])), fallback
    )
    auth, data = None, []
    for i, (params, body) in enumerate(handlers):
        if i == auth_i:
            flags = re.findall(r"\b(\w+)\s*=\s*true\b", body)
            others = " ".join(b for j, (_p, b) in enumerate(handlers) if j != i)
            # the flag another handler tests, else one named for auth, else the first
            flag = next(
                (f for f in flags if re.search(rf"\b{f}\b", others)),
                next((f for f in flags if "auth" in f.lower()), flags[0]),
            )
            auth = (params, body, flag)
        else:
            data.append((params, body))
    return src, auth, data


def _mentions_pin(code: str, body: str) -> bool:
    """``body`` compares against 0xDEADBEEF (any spelling) or memcmp()s a PIN."""
    if re.search(r"\bmemcmp\s*\(", body):
        return True
    return any(
        _const_value(code, tok) == _PIN
        for tok in re.findall(
            r"\b(?:0[xX][0-9a-fA-F]+|\d+)[uUlL]*\b|\b[A-Za-z_]\w*\b", body
        )
    )


def _negates(cond: str, flag: str) -> bool:
    return bool(re.search(
        rf"!\s*\(?\s*{flag}\b|\b{flag}\s*==\s*(?:false|0)\b|\b(?:false|0)\s*==\s*{flag}\b",
        cond,
    ))


def _rejects_unauthenticated(body: str, flag: str) -> bool:
    """An unauthenticated write is refused with an error before any data is stored."""
    store = _STORE.search(body)
    store_at = store.start() if store else len(body)
    for st in _if_statements(body):
        if st["start"] > store_at:
            break
        cond = st["cond"]
        if not re.search(rf"\b{flag}\b", cond):
            continue
        then = body[st["then"][0] : st["then"][1]]
        if _negates(cond, flag):
            if _ERR_RETURN.search(then):
                return True
        elif st["then"][0] < store_at < st["then"][1]:
            # if (flag) { ...store...; return len; } ... return BT_GATT_ERR(...)
            rest = body[st["else"][0] : st["else"][1]] if st["else"] else body[st["then"][1] :]
            if _ERR_RETURN.search(rest):
                return True
    return False


def _bounded(body: str, len_p: str, off_p: str) -> bool:
    """The write length/offset is bounded against the buffer before storing."""
    store = _STORE.search(body)
    store_at = store.start() if store else len(body)
    size_tok = r"(?:sizeof|ARRAY_SIZE|[A-Z][A-Z0-9_]{2,}|\d{2,})"
    for st in _if_statements(body):
        if st["start"] > store_at:
            break
        cond = st["cond"]
        if (
            re.search(rf"\b(?:{len_p}|{off_p})\b", cond)
            and re.search(r"[<>]", cond)
            and re.search(size_tok, cond)
            and _ERR_RETURN.search(body[st["then"][0] : st["then"][1]])
        ):
            return True
    clamp = re.search(rf"\b{len_p}\s*=\s*(?:MIN|min)\s*\(", body[:store_at])
    return bool(clamp)


def _pin_len_checked(code: str, body: str, len_p: str, buf_p: str) -> bool:
    """The PIN write length is compared with 4 bytes before the PIN is read."""
    read = re.search(
        rf"\b(?:memcpy|memcmp|sys_get_\w+|UNALIGNED_GET)\s*\(|\b{buf_p}\s*\[|\*\s*\(\s*(?:const\s+)?u?int32_t",
        body,
    )
    read_at = read.start() if read else len(body)
    rel = r"(?:!=|==|<=|>=|<|>)"
    for st in _if_statements(body):
        if st["start"] > read_at:
            break
        for m in re.finditer(
            rf"\b{len_p}\s*{rel}\s*(sizeof\s*\([^)]*\)|[\w]+)|(sizeof\s*\([^)]*\)|\w+)\s*{rel}\s*{len_p}\b",
            st["cond"],
        ):
            other = m.group(1) or m.group(2)
            if _is_sizeof(code, other) or _const_value(code, other) == 4:
                return True
    return False


def _is_sizeof(code: str, token: str, depth: int = 3) -> bool:
    """``token`` is a ``sizeof(...)`` expression, directly or via ``#define``/const."""
    token = token.strip()
    if token.startswith("sizeof"):
        return True
    if depth == 0 or not re.fullmatch(r"\w+", token):
        return False
    m = re.search(rf"#define\s+{token}\s+([^\n]+)", code) or re.search(
        rf"\bconst\s+[\w\s]*\b{token}\s*=\s*([^;]+);", code
    )
    if not m:
        return False
    value = re.sub(r"/\*.*?\*/|//.*", "", m.group(1)).strip().strip("()").strip()
    return _is_sizeof(code, value, depth - 1)


def _pin_compare(code: str, body: str, flag: str):
    """The ``if`` that compares the received PIN with 0xDEADBEEF (or memcmp).

    Returns ``(if_statement, negative)``; ``negative`` means the condition is
    true on a mismatch. When no comparison names the PIN (byte-wise compares),
    the ``if`` whose block sets the flag, or else the last ``!=`` test before the
    flag is set, stands in for it.
    """
    ifs = _if_statements(body)
    for st in ifs:
        cond = st["cond"]
        if "memcmp" in cond:
            negative = not re.search(r"!\s*memcmp|memcmp\s*\([^;]*\)\s*==\s*0", cond)
            return st, negative
        for m in re.finditer(r"(!=|==)", cond):
            sides = re.findall(r"\w+", cond[max(0, m.start() - 40) : m.end() + 40])
            if any(_const_value(code, t) == _PIN for t in sides):
                return st, m.group(1) == "!="
    set_at = [m.start() for m in re.finditer(rf"\b{flag}\s*=\s*true\b", body)]
    if not set_at:
        return None, False
    for st in reversed(ifs):
        if st["then"][0] <= set_at[0] < st["then"][1]:
            return st, False
    before = [st for st in ifs if st["then"][1] <= set_at[0] and "!=" in st["cond"]]
    return (before[-1], True) if before else (None, False)


def _dfu_safety_checks(code: str) -> list[CheckDetail]:
    src, auth, data = _handlers(code)
    out: list[CheckDetail] = []

    # (a) data handler refuses unauthenticated writes with an error, before storing
    flag = auth[2] if auth else None
    data_ok = bool(flag and data) and all(_rejects_unauthenticated(b, flag) for _p, b in data)
    out.append(CheckDetail(
        check_name="dfu_data_rejected_unless_authenticated",
        passed=data_ok,
        expected="DFU data write handler tests the auth flag first and returns an ATT error when unauthenticated",
        actual="present" if data_ok else "unauthenticated data accepted or reported as success",
        check_type="constraint",
    ))

    # (b) data handler bounds offset/len against the firmware buffer before storing
    # Only handlers that store data must bound it: a separate control/commit
    # characteristic that copies nothing has no buffer to overflow.
    storing = [(p, b) for p, b in data if _STORE.search(b)]
    bounded = bool(storing) and all(
        len(p) >= 5 and _bounded(b, p[3], p[4]) for p, b in storing
    )
    out.append(CheckDetail(
        check_name="dfu_data_write_bounded",
        passed=bounded,
        expected="offset/len compared with the firmware buffer size (error returned) before the copy",
        actual="present" if bounded else "missing — write can overflow firmware_buf",
        check_type="constraint",
    ))

    # (c)-(e) auth handler: 4-byte length check, error on wrong PIN, flag set only on match
    len_ok = wrong_rejected = flag_after_match = False
    if auth and len(auth[0]) >= 5:
        params, body, flag = auth
        len_ok = _pin_len_checked(code, body, params[3], params[2])
        st, negative = _pin_compare(code, body, flag)
        set_at = [m.start() for m in re.finditer(rf"\b{flag}\s*=\s*true\b", body)]
        if st:
            then = body[st["then"][0] : st["then"][1]]
            if negative:
                wrong_rejected = bool(_ERR_RETURN.search(then))
                flag_after_match = all(p >= st["then"][1] for p in set_at)
            else:
                rest = body[st["else"][0] : st["else"][1]] if st["else"] else body[st["then"][1] :]
                wrong_rejected = bool(_ERR_RETURN.search(rest))
                flag_after_match = all(st["then"][0] <= p < st["then"][1] for p in set_at)
            flag_after_match = flag_after_match and bool(set_at)
    out.append(CheckDetail(
        check_name="auth_pin_length_checked",
        passed=len_ok,
        expected="PIN write length compared with 4 bytes before the PIN is read",
        actual="present" if len_ok else "missing — short writes read past the buffer",
        check_type="constraint",
    ))
    out.append(CheckDetail(
        check_name="wrong_pin_returns_error",
        passed=wrong_rejected,
        expected="A PIN other than 0xDEADBEEF returns an ATT error",
        actual="present" if wrong_rejected else "wrong PIN not rejected with an error",
        check_type="constraint",
    ))
    out.append(CheckDetail(
        check_name="auth_flag_set_only_on_pin_match",
        passed=flag_after_match,
        expected="is_authenticated set true only on the PIN-match path",
        actual="correct" if flag_after_match else "flag set outside the PIN-match path",
        check_type="constraint",
    ))

    # (f) security level L2 or higher
    levels = []
    for m in re.finditer(r"\bbt_conn_set_security\s*\(", src):
        args = _call_args(src, m.end() - 1)
        lvl = args[1] if len(args) > 1 else ""
        d = re.search(rf"#define\s+{re.escape(lvl)}\s+(\w+)", code) if re.fullmatch(r"\w+", lvl) else None
        levels.append(d.group(1) if d else lvl)
    sec_ok = bool(levels) and all(
        re.search(r"BT_SECURITY_(?:L[234]|FIPS|MEDIUM|HIGH)\b", lv) for lv in levels
    )
    out.append(CheckDetail(
        check_name="security_level_l2_or_higher",
        passed=sec_ok,
        expected="bt_conn_set_security() with BT_SECURITY_L2 or higher",
        actual=f"levels={levels}",
        check_type="constraint",
    ))

    # (g) blank-flash guard reports the right verdict (0xFF -> failed)
    direction_ok = True
    for m in re.finditer(
        r"\w+\s*\[\s*0\s*\]\s*(==|!=)\s*(0[xX][fF]{2}|255|UINT8_MAX)\b"
        r"|(0[xX][fF]{2}|255|UINT8_MAX)\s*(==|!=)\s*\w+\s*\[\s*0\s*\]",
        src,
    ):
        is_blank = (m.group(1) or m.group(4)) == "=="
        verdict = None
        enclosing = [st for st in _if_statements(src) if st["start"] < m.start() < st["then"][0]]
        if enclosing:
            st = enclosing[-1]
            then = code[st["then"][0] : st["then"][1]].lower()
            if "fail" in then and "pass" not in then:
                verdict = "fail"
            elif "pass" in then and "fail" not in then:
                verdict = "pass"
        else:
            tern = re.match(r"[^;?]*\?\s*\"([^\"]*)\"", code[m.end() :])
            if tern:
                verdict = "fail" if "fail" in tern.group(1).lower() else "pass" if "pass" in tern.group(1).lower() else None
        if verdict is not None and (verdict == "fail") != is_blank:
            direction_ok = False
    # (h) the auth PIN constant is 0xDEADBEEF: as one integer (literal, #define,
    # const, decimal) or as its four bytes in either byte order
    out.append(CheckDetail(
        check_name="auth_pin_is_0xdeadbeef",
        passed=_names_deadbeef(code),
        expected="PIN compared with 0xDEADBEEF",
        actual="present" if _names_deadbeef(code) else "no 0xDEADBEEF constant (byte-swapped or other PIN)",
        check_type="constraint",
    ))

    # (i) the blank-flash guard tests the first firmware byte against 0xFF
    blank_vals = _first_byte_compare_values(code, src)
    blank_ok = not blank_vals or 0xFF in blank_vals
    out.append(CheckDetail(
        check_name="blank_guard_tests_0xff",
        passed=blank_ok,
        expected="firmware_buf[0] compared with 0xFF (erased flash)",
        actual="ok" if blank_ok else f"first byte compared with {sorted(hex(v) for v in blank_vals)}",
        check_type="constraint",
    ))

    out.append(CheckDetail(
        check_name="blank_image_reported_failed",
        passed=direction_ok,
        expected="firmware_buf[0] == 0xFF reported as validation failed, otherwise passed",
        actual="correct" if direction_ok else "pass/fail verdicts inverted",
        check_type="constraint",
    ))
    return out


def _names_deadbeef(code: str) -> bool:
    src = _blank_noise(code)
    for tok in re.findall(r"\b(?:0[xX][0-9a-fA-F]+|\d+)[uUlL]*\b", src):
        if _const_value(code, tok) == _PIN:
            return True
    byte = r"0[xX]0*{}[uU]?\b"
    fwd = r"\W+".join(byte.format(b) for b in ("[dD][eE]", "[aA][dD]", "[bB][eE]", "[eE][fF]"))
    rev = r"\W+".join(byte.format(b) for b in ("[eE][fF]", "[bB][eE]", "[aA][dD]", "[dD][eE]"))
    spaced = r"[\s\S]{1,160}?"  # a byte list, a && chain or one if per byte
    return bool(
        re.search(fwd.replace(r"\W+", spaced), src) or re.search(rev.replace(r"\W+", spaced), src)
    )


_FW_NAME = re.compile(r"fw|firm|image|img|dfu", re.IGNORECASE)


def _first_byte_compare_values(code: str, src: str) -> set[int]:
    """Values the first byte of the firmware buffer is compared with (== / !=)."""
    vals: set[int] = set()
    first = r"(?:(\w+)\s*\[\s*0\s*\]|\*\s*\(?\s*(?:\(\s*[\w\s]+\*\s*\)\s*)?(\w+)\s*\)?)"
    other = r"(\(\s*\w+\s*\)\s*)?(0[xX][0-9a-fA-F]+[uU]?|\d+[uU]?|[A-Z_][A-Z0-9_]*)"
    for m in re.finditer(rf"{first}\s*(?:==|!=)\s*{other}", src):
        name, value = m.group(1) or m.group(2), m.group(4)
        if name and _FW_NAME.search(name):
            v = 0xFF if value == "UINT8_MAX" else _const_value(code, value)
            if v is not None:
                vals.add(v)
    for m in re.finditer(rf"{other}\s*(?:==|!=)\s*{first}", src):
        name, value = m.group(3) or m.group(4), m.group(2)
        if name and _FW_NAME.search(name):
            v = 0xFF if value == "UINT8_MAX" else _const_value(code, value)
            if v is not None:
                vals.add(v)
    return vals
