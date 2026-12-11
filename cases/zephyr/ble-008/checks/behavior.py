"""Behavioral checks for BLE central (scanner + connect)."""

import re

from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import extract_function_body

_BLE_HALLUCINATED_APIS = [
    "BLEDevice.connect",
    "BLEDevice.init",
    "gap_connect(",
    "ble_gap_connect(",
    "esp_ble_gap_",
    "esp_bt_",
    "nimble_port_",
]


def _result_checked(code: str, api: str) -> bool:
    """``api``'s return value is tested by an ``if`` (directly or via a variable)."""
    c = strip_string_literals(strip_comments(code))
    if re.search(rf"if\s*\(\s*\(?\s*!?\s*(?:\w+\s*=\s*)?{api}\s*\(", c):
        return True
    for m in re.finditer(rf"\b(\w+)\s*=\s*{api}\s*\(", c):
        var = m.group(1)
        rest = c[m.end():]
        reassigned = re.search(rf"\b{var}\s*=[^=]", rest)
        if reassigned:
            rest = rest[: reassigned.start()]
        if re.search(rf"\bif\s*\([^)]*\b{var}\b", rest):
            return True
    return False


def _callback_name(code: str, field: str) -> str:
    """Function assigned to ``.field`` in the conn-callback struct (or ``field``)."""
    match = re.search(
        rf"\.{field}\s*=\s*(\w+)", strip_string_literals(strip_comments(code))
    )
    return match.group(1) if match else field


def _reaches(code: str, func: str, apis: set[str], depth: int = 3) -> bool:
    """True when ``func``'s body calls one of ``apis``, following helpers.

    Callbacks are often factored (``connected`` -> ``start_discovery`` ->
    ``bt_gatt_discover``), and a body regex that stops at the first ``}`` only
    sees the first nested block. Brace-matched bodies, comments and strings
    ignored.
    """
    bodies = dict(function_bodies(strip_string_literals(strip_comments(code))))

    def walk(name: str, budget: int, seen: frozenset[str]) -> bool:
        for match in re.finditer(r"\b(\w+)\s*\(", bodies.get(name, "")):
            callee = match.group(1)
            if callee in apis:
                return True
            if budget > 0 and callee in bodies and callee not in seen:
                if walk(callee, budget - 1, seen | {callee}):
                    return True
        return False

    return walk(func, depth, frozenset({func}))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate BLE central scan-connect-discover ordering and ref management."""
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

    # Check 2: bt_enable before bt_le_scan_start (ordering)
    # Follow the call flow: a scan *restart* in the disconnected callback sits
    # above main() in the file but runs long after bt_enable().
    enable_before_scan = ordered_in_call_flow(
        generated_code, ["bt_enable"], ["bt_le_scan_start"]
    )
    details.append(
        CheckDetail(
            check_name="bt_enable_before_scan",
            passed=enable_before_scan,
            expected="bt_enable() before bt_le_scan_start()",
            actual="correct" if enable_before_scan else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: scan before connect (both must be present)
    has_scan_start = scoped_contains(generated_code, 'bt_le_scan_start', scope='code_only')
    has_conn_create = scoped_contains(generated_code, 'bt_conn_le_create', scope='code_only')
    scan_before_connect = has_scan_start and has_conn_create
    details.append(
        CheckDetail(
            check_name="scan_before_connect",
            passed=scan_before_connect,
            expected="bt_le_scan_start() present (scanning initiated before connecting)",
            actual="correct" if scan_before_connect else "wrong order — must scan to find device first",
            check_type="constraint",
        )
    )

    # Check 4: bt_conn_unref called in disconnected callback (ref management)
    unref_in_disconnected = _reaches(
        generated_code, _callback_name(generated_code, "disconnected"), {"bt_conn_unref"}
    )
    details.append(
        CheckDetail(
            check_name="conn_unref_in_disconnected",
            passed=unref_in_disconnected,
            expected="bt_conn_unref() called in disconnected callback",
            actual="present" if unref_in_disconnected else "missing — connection ref leaked",
            check_type="constraint",
        )
    )

    # Check 5: GATT discovery started from the connected callback
    discover_after_connected = _reaches(
        generated_code, _callback_name(generated_code, "connected"), {"bt_gatt_discover"}
    )
    details.append(
        CheckDetail(
            check_name="discovery_after_connected",
            passed=discover_after_connected,
            expected="bt_gatt_discover() called inside connected callback",
            actual="correct" if discover_after_connected else "wrong — discovery before connection established",
            check_type="constraint",
        )
    )

    # Check 6: scan stopped before connecting (stop scan then connect)
    scan_stop_pos = find_in_code(generated_code, "bt_le_scan_stop")
    create_pos = find_in_code(generated_code, "bt_conn_le_create")
    stop_before_create = (
        scan_stop_pos != -1 and create_pos != -1 and scan_stop_pos < create_pos
    )
    details.append(
        CheckDetail(
            check_name="scan_stopped_before_connect",
            passed=stop_before_create,
            expected="bt_le_scan_stop() called before bt_conn_le_create()",
            actual="correct" if stop_before_create else "scanning while connecting causes conflicts",
            check_type="constraint",
        )
    )

    # Check 7: default_conn set to NULL after disconnect
    # Inside the disconnected callback itself: any `= NULL` in the file passed.
    has_null_assign = _conn_cleared_on_disconnect(generated_code)
    details.append(
        CheckDetail(
            check_name="default_conn_cleared_on_disconnect",
            passed=has_null_assign,
            expected="default_conn set to NULL after disconnection",
            actual="present" if has_null_assign else "missing — stale pointer after disconnect",
            check_type="constraint",
        )
    )

    # Check 8: a bt_enable() failure is detected. The prompt only says to call
    # bt_enable(NULL) then bt_le_scan_start(); if bt_enable() fails,
    # bt_le_scan_start() returns -EAGAIN (BT_DEV_READY unset), so checking
    # either result surfaces it. Both unchecked = scanning silently never starts.
    has_enable_check = _result_checked(generated_code, "bt_enable") or _result_checked(
        generated_code, "bt_le_scan_start"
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

    # Check 9: conn_cleanup_on_failed_connect (error path cleanup in connected callback)
    # LLMs often handle the happy path but forget bt_conn_unref + NULL assignment when err != 0.
    conn_cleanup_ok = _connect_error_path_cleans_up(generated_code)
    details.append(
        CheckDetail(
            check_name="conn_cleanup_on_failed_connect",
            passed=conn_cleanup_ok,
            expected=(
                "In connected callback error block: bt_conn_unref() called "
                "and connection pointer set to NULL"
            ),
            actual=(
                "present" if conn_cleanup_ok
                else "missing — connection ref leaked on failed connect"
            ),
            check_type="constraint",
        )
    )

    # Check: the discovery callback prints the discovered *service* UUID.
    # For a primary-service attribute, attr->uuid is the 0x2800 declaration
    # type; the service's own UUID is in the bt_gatt_service_val that
    # attr->user_data points to. Printing only the handle is not a UUID.
    clean = strip_string_literals(strip_comments(generated_code))
    disc_name = _callback_name(generated_code, "func")
    disc_body = extract_function_body(clean, disc_name) if disc_name != "func" else None
    if disc_body is None:
        sig = re.search(
            r"\b(\w+)\s*\([^)]*struct\s+bt_gatt_discover_params\s*\*[^)]*\)\s*\{", clean
        )
        disc_body = extract_function_body(clean, sig.group(1)) if sig else None
    prints_uuid = disc_body is not None and "user_data" in disc_body and bool(
        re.search(r"\bbt_uuid_to_str\s*\(|\bBT_UUID_(?:16|32|128)\s*\(", disc_body)
    )
    details.append(
        CheckDetail(
            check_name="discovery_prints_service_uuid",
            passed=prints_uuid,
            expected="Discovery callback converts the service UUID from attr->user_data and prints it",
            actual="present" if prints_uuid else "missing — service UUID not printed",
            check_type="constraint",
        )
    )

    # Check: the target-name match is exact (length compared too), so a device
    # whose name is a prefix of the target is not connected to.
    exact = _name_match_exact(generated_code)
    details.append(
        CheckDetail(
            check_name="target_name_match_exact",
            passed=exact,
            expected="advertised name compared with the target including its length",
            actual="exact" if exact else "prefix match — length not compared",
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


def _name_match_exact(code: str) -> bool:
    """The advertised-name comparison is exact, not a prefix match.

    A ``memcmp``/``strncmp`` of the name must sit in a function that also
    compares a length with the target's length (``data_len == strlen(NAME)``,
    ``len != sizeof(NAME) - 1``, ...); ``strcmp`` on a terminated copy is exact
    by itself. Without a name comparison at all there is nothing to judge.
    """
    src = _blank_noise(code)
    calls = [
        m for m in re.finditer(r"\b(memcmp|strncmp|strcmp)\s*\(", src)
        if re.search(r"name|NAME", " ".join(_call_args(code, m.end() - 1)))
    ]
    if not calls:
        return True
    target_lens = _target_length_names(src)
    funcs = []
    for m in re.finditer(r"\b(\w+)\s*\([^;{)]*\)\s*\{", src):
        fd = _func_def(src, m.group(1))
        if fd and fd[1] - 1 == src.find("{", m.start()):
            funcs.append((fd[1], fd[2]))
    for m in calls:
        if m.group(1) == "strcmp":
            continue
        span = next(((a, b) for a, b in funcs if a <= m.start() < b), (0, len(src)))
        body = src[span[0] : span[1]]
        length_eq = _length_compared(body, target_lens)
        if not length_eq:
            return False
    return True


def _connect_error_path_cleans_up(code: str) -> bool:
    """connected()'s error branch releases the stored ref and NULLs the pointer.

    The callback is resolved from ``.connected = fn`` (else a function named
    ``connected``) and its error parameter is its second parameter, whatever
    it is called. The branch is the block of ``if (<err>)`` / ``if (<err> != 0)``
    or the ``else`` of ``if (!<err>)`` / ``if (<err> == 0)``.
    """
    src = _blank_noise(code)
    cb = re.search(r"\.connected\s*=\s*&?\s*(\w+)", src)
    fd = _func_def(src, cb.group(1) if cb else "connected")
    if not fd or len(fd[0]) < 2:
        return False
    err = re.escape(fd[0][1])
    body_start, body_end = fd[1], fd[2]
    positive = rf"\(\s*{err}\s*(?:!=\s*0\w*\s*)?\)"
    negative = rf"\(\s*(?:!\s*{err}|{err}\s*==\s*0\w*)\s*\)"
    for m in re.finditer(r"\bif\s*(\()", src[body_start:body_end]):
        open_paren = body_start + m.start(1)
        close_paren = _match_close(src, open_paren)
        cond = src[open_paren : close_paren + 1]
        block = _branch_after(src, close_paren + 1)
        if re.fullmatch(positive, cond):
            branch = block
        elif re.fullmatch(negative, cond) and block is not None:
            branch = _else_branch(src, block[1])
        else:
            continue
        if branch is None:
            continue
        text = src[branch[0] : branch[1]]
        if re.search(r"\bbt_conn_unref\s*\(", text) and re.search(
            r"\b\w+\s*=\s*NULL\b", text
        ):
            return True
    return False


def _branch_after(src: str, pos: int) -> tuple[int, int] | None:
    """Span of the statement or ``{...}`` block that starts at/after ``pos``."""
    m = re.match(r"\s*", src[pos:])
    start = pos + m.end()
    if start >= len(src):
        return None
    if src[start] == "{":
        return start, _match_close(src, start) + 1
    end = src.find(";", start)
    return (start, end + 1) if end != -1 else None


def _else_branch(src: str, pos: int) -> tuple[int, int] | None:
    """Span of the ``else`` branch following an if-block that ends at ``pos``."""
    m = re.match(r"\s*else\b", src[pos:])
    return _branch_after(src, pos + m.end()) if m else None


_TARGET_LEN_EXPR = r"\b(?:strlen|sizeof|ARRAY_SIZE)\s*\("


def _target_length_names(src: str) -> set[str]:
    """Names holding the target name's length.

    Locals/globals initialised or assigned from ``strlen``/``sizeof``/
    ``ARRAY_SIZE`` and macros defined from them, plus ``*LEN`` constants.
    """
    names = set(
        re.findall(rf"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?\(?\s*{_TARGET_LEN_EXPR}", src)
    )
    names |= set(
        re.findall(rf"^\s*#\s*define\s+(\w+)\s+.*{_TARGET_LEN_EXPR}", src, re.M)
    )
    names |= set(re.findall(r"\b([A-Z][A-Z0-9_]*LEN)\b", src))
    return names


def _operand(src: str, pos: int, step: int) -> str:
    """Operand text next to a comparison operator, walking ``step`` (+1/-1).

    Stops at an unbalanced bracket, ``&&``/``||``, or a statement boundary.
    """
    open_, close = ("(", ")") if step > 0 else (")", "(")
    depth = 0
    i = pos
    while 0 <= i < len(src):
        c = src[i]
        if c == open_:
            depth += 1
        elif c == close:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (
            c in ";{},?" or src[i : i + 2] in ("&&", "||") or src[i - 1 : i + 1] in ("&&", "||")
        ):
            break
        i += step
    return src[pos:i] if step > 0 else src[i + 1 : pos + 1]


def _length_compared(body: str, target_lens: set[str]) -> bool:
    """Some ``==``/``!=`` compares a length with the target name's length.

    One side holds the target length (``strlen(NAME)``, ``sizeof(NAME) - 1``,
    a variable initialised from one, a ``*LEN`` constant); the other side is a
    different ``*len*`` value, possibly cast or adjusted
    (``(size_t)(field_len - 1) == target_len``).
    """

    def is_target(side: str) -> bool:
        return bool(re.search(_TARGET_LEN_EXPR, side)) or any(
            re.search(rf"\b{re.escape(n)}\b", side) for n in target_lens
        )

    def is_len(side: str) -> bool:
        side = re.sub(rf"{_TARGET_LEN_EXPR}[^)]*\)", " ", side)
        idents = re.findall(r"\b\w*len\w*\b", side, re.I)
        return any(i not in target_lens for i in idents)

    for m in re.finditer(r"[=!]=", body):
        lhs = _operand(body, m.start() - 1, -1)
        rhs = _operand(body, m.end(), 1)
        if (is_target(lhs) and is_len(rhs)) or (is_target(rhs) and is_len(lhs)):
            return True
    return False
