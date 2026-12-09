"""Behavioral checks for CoAP client GET request."""

import re

from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import function_bodies
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import api_called_repeatedly
from embedeval.check_utils import expand_string_defines
from embedeval.check_utils import has_api_call
from embedeval.check_utils import strip_comments


# --- safety rules (seeded-bug audit 2026-12) ---
# Result-flow helpers: where an API's return value is tested and what the
# branches that test it do. Comments and string literals are blanked first.


def _fl_blank(code: str) -> str:
    def _b(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = blank_comments(code)
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', _b, code)
    return re.sub(r"'(?:[^'\\\n]|\\.)+'", _b, code)

def _fl_stmt_start(code: str, pos: int) -> int:
    return max(code.rfind(ch, 0, pos) for ch in ";{}") + 1

def _fl_close(code: str, open_idx: int, pair: str = "()") -> int:
    depth = 0
    for i in range(open_idx, len(code)):
        if code[i] == pair[0]:
            depth += 1
        elif code[i] == pair[1]:
            depth -= 1
            if depth == 0:
                return i
    return len(code) - 1

def _fl_stmt(code: str, pos: int) -> tuple[int, int]:
    """Span of the statement starting at ``pos`` (a block, an if, or `...;`)."""
    i = pos
    while i < len(code) and code[i].isspace():
        i += 1
    if i < len(code) and code[i] == "{":
        return i, _fl_close(code, i, "{}") + 1
    m = re.match(r"(?:if|while|for|switch)\s*\(", code[i:])
    if m:
        cl = _fl_close(code, i + m.end() - 1)
        _s, end = _fl_stmt(code, cl + 1)
        if code[i:i + 2] == "if":
            el = re.match(r"\s*else\b", code[end:])
            if el:
                _s, end = _fl_stmt(code, end + el.end())
        return i, end
    end = code.find(";", i)
    return i, (len(code) if end == -1 else end + 1)

_FL_SIG = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", re.MULTILINE | re.DOTALL)

def _fl_functions(b: str) -> list[tuple[str, int, int]]:
    out = []
    for m in _FL_SIG.finditer(b):
        if m.group(1) in ("if", "while", "for", "switch"):
            continue
        ob = m.end() - 1
        out.append((m.group(1), ob, _fl_close(b, ob, "{}")))
    return out

def _fl_enclosing(funcs: list[tuple[str, int, int]], pos: int) -> tuple[str, int, int] | None:
    for f in funcs:
        if f[1] < pos <= f[2]:
            return f
    return None

def _fl_sites(b: str, name: str) -> list[int]:
    sites = []
    for m in re.finditer(rf"\b{re.escape(name)}\s*\(", b):
        prev = re.search(r"(\w+|\S)\s*$", b[: m.start()])
        tok = prev.group(1) if prev else ""
        if tok == "*" or (re.fullmatch(r"\w+", tok) and tok not in ("return", "else", "do", "case")):
            continue  # definition / prototype
        sites.append(m.start())
    return sites

def _fl_cond(b: str, pos: int) -> dict | None:
    """If ``pos`` sits inside an if/while/switch condition, describe it."""
    st = _fl_stmt_start(b, pos)
    heads = list(re.finditer(r"\b(if|while|switch)\s*\(", b[st:pos]))
    if not heads:
        return None
    op = st + heads[-1].end() - 1
    cl = _fl_close(b, op)
    if cl < pos:
        return None
    t0, t1 = _fl_stmt(b, cl + 1)
    rec = {"kind": heads[-1].group(1), "cond": b[op:cl + 1], "then": (t0, t1), "else": None}
    el = re.match(r"\s*else\b", b[t1:]) if rec["kind"] == "if" else None
    if el:
        rec["else"] = _fl_stmt(b, t1 + el.end())
    return rec

def _fl_uses(code: str, func: str) -> list[tuple[int, list]]:
    """Per call site of ``func``: how its result is used.

    Each use is ('cond', record) or ('return', enclosing-function-name).
    """
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    result = []
    for site in _fl_sites(b, func):
        uses: list = []
        enc = _fl_enclosing(funcs, site)
        fn_end = enc[2] if enc else len(b)
        rec = _fl_cond(b, site)
        lead = b[_fl_stmt_start(b, site):site]
        if rec:
            uses.append(("cond", rec))
        if not rec and re.search(r"\breturn\s*(?:\(\s*\w+\s*\)\s*)?$", lead):
            uses.append(("return", enc[0] if enc else None))
        else:
            # `x = f()` (also inside a condition: `while ((n = recv()) > 0)`)
            a = re.search(r"\b(\w+)\s*=\s*(?:\(\s*[\w\s\*]+\)\s*)?$", lead)
            if a:
                var = a.group(1)
                start = b.find(";", site)
                for occ in re.finditer(rf"\b{re.escape(var)}\b", b[:fn_end]):
                    if occ.start() <= start:
                        continue
                    if re.match(r"\s*=[^=]", b[occ.end():]):
                        break  # reassigned before any test
                    r2 = _fl_cond(b, occ.start())
                    if r2:
                        uses.append(("cond", r2))
                        continue
                    if re.search(r"\breturn\b", b[_fl_stmt_start(b, occ.start()):occ.start()]):
                        uses.append(("return", enc[0] if enc else None))
                        break
        result.append((site, uses))
    return result

def _fl_site_checked(code: str, uses: list, depth: int) -> bool:
    for kind, info in uses:
        if kind == "cond":
            return True
        if kind == "return":
            if not info or info == "main" or not _fl_sites(_fl_blank(code), info):
                return True  # main / callback: the caller is the runtime
            if depth > 0 and _fl_checked(code, info, depth - 1):
                return True
    return False

def _fl_checked(code: str, func: str, depth: int = 2) -> bool:
    """Some call of ``func`` has its result tested (or propagated to a test)."""
    return any(_fl_site_checked(code, u, depth) for _s, u in _fl_uses(code, func))

def _fl_has_closer(b: str, text: str, closers: tuple) -> bool:
    return any(re.search(rf"\b{re.escape(c)}\s*\(", text) for c in closers)

def _fl_branch_releases(b: str, span: tuple[int, int], fn: tuple | None, closers: tuple) -> bool:
    text = b[span[0]:span[1]]
    if _fl_has_closer(b, text, closers):
        return True
    g = re.search(r"\bgoto\s+(\w+)", text)
    if g and fn:
        lab = re.search(rf"\b{re.escape(g.group(1))}\s*:(?!:)", b[fn[1]:fn[2]])
        if lab and _fl_has_closer(b, b[fn[1] + lab.end():fn[2]], closers):
            return True
    return False

def _fl_error_branches_release(code: str, func: str, closers: tuple, owners: tuple = ()) -> bool:
    """Every branch that returns/gotos after testing ``func``'s result releases.

    Only branches that leave the function are judged (a `break` out of a
    loop reaches the close after it), and with ``owners`` only in functions
    that acquire the resource themselves (a helper that merely reports the
    failure to its caller owns nothing to release).
    """
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    for site, uses in _fl_uses(code, func):
        fn = _fl_enclosing(funcs, site)
        if owners and fn and not any(_fl_sites(b[fn[1]:fn[2]], o) for o in owners):
            continue
        for kind, info in uses:
            if kind != "cond":
                continue
            for span in (info["then"], info["else"]):
                if not span:
                    continue
                text = b[span[0]:span[1]]
                if not re.search(r"\b(?:return|goto|exit|_exit)\b", text):
                    continue
                if not _fl_branch_releases(b, span, fn, closers):
                    return False
    return True

def _fl_released_after(
    code: str, func: str, closers: tuple, depth: int = 2, arg: str | None = None
) -> bool:
    """After the (last) call of ``func``, the normal path reaches a closer.

    Closer calls inside the branches that test ``func``'s result are error
    paths and do not count; a closer in a caller after the helper returns does.
    """
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    uses = _fl_uses(code, func)
    if not uses:
        return False
    site, su = uses[-1]
    fn = _fl_enclosing(funcs, site)
    end = fn[2] if fn else len(b)
    excluded = []
    for kind, info in su:
        if kind == "cond":
            for span in (info["then"], info["else"]):
                if span and re.search(r"\b(?:return|goto|exit|_exit|break)\b", b[span[0]:span[1]]):
                    excluded.append(span)
    tail = (rf"\s*{re.escape(arg)}\b" if arg else "")
    for c in closers:
        for m in re.finditer(rf"\b{re.escape(c)}\s*\({tail}", b[:end]):
            if m.start() > site and not any(s <= m.start() < e for s, e in excluded):
                return True
    if fn and depth > 0 and fn[0] != "main":
        return _fl_released_after(code, fn[0], closers, depth - 1, arg)
    return False


_CLOSERS = ("zsock_close", "close")
_OWNERS = ("zsock_socket", "socket")


def _api(code: str, *names: str) -> str:
    """First of the equivalent API spellings that the code calls."""
    b = _fl_blank(code)
    for n in names:
        if _fl_sites(b, n):
            return n
    return names[0]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate CoAP client behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: CON message type used (reliable delivery), not NON
    has_con = scoped_contains(generated_code, 'COAP_TYPE_CON', scope='code_only')
    has_non = scoped_contains(generated_code, 'COAP_TYPE_NON', scope='code_only')
    details.append(
        CheckDetail(
            check_name="coap_con_message_type",
            passed=has_con,
            expected="COAP_TYPE_CON used for reliable GET request",
            actual=f"CON={has_con}, NON={has_non}",
            check_type="exact_match",
        )
    )

    # Check 2: Token is set (non-zero length token, common LLM failure: no token)
    has_token = (
        "token" in generated_code.lower()
        and (scoped_contains(generated_code, '0x0', scope='code_only') or scoped_contains(generated_code, '{0x', scope='code_only') or scoped_contains(generated_code, 'token[]', scope='code_only')
             or scoped_contains(generated_code, 'sizeof(token)', scope='code_only') or scoped_contains(generated_code, 'token_len', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="token_set",
            passed=has_token,
            expected="Non-zero token set in CoAP packet",
            actual="present" if has_token else "missing — token may be zero-length",
            check_type="constraint",
        )
    )

    # Check 3: coap_packet_init called before append_option (ordering)
    init_pos = find_in_code(generated_code, "coap_packet_init(")
    opt_pos = find_in_code(generated_code, "coap_packet_append_option(")
    # An option-appending helper defined above the init call site is correct —
    # it cannot run before the caller inits the packet. So the order is only
    # judged where it is actually observable: inside a single function.
    appends_before_init = any(
        "coap_packet_init" in body
        and "coap_packet_append_option" in body
        and body.find("coap_packet_append_option") < body.find("coap_packet_init")
        for _name, body in function_bodies(generated_code)
    )
    order_ok = init_pos != -1 and opt_pos != -1 and not appends_before_init
    details.append(
        CheckDetail(
            check_name="init_before_append_option",
            passed=order_ok,
            expected="coap_packet_init() called before coap_packet_append_option()",
            actual="correct" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 4: Standard CoAP port used (5683)
    has_coap_port = scoped_contains(generated_code, '5683', scope='code_only')
    details.append(
        CheckDetail(
            check_name="coap_standard_port",
            passed=has_coap_port,
            expected="Standard CoAP port 5683 used",
            actual="present" if has_coap_port else "missing — wrong port",
            check_type="exact_match",
        )
    )

    # Check 5: Response parsed with coap_packet_parse
    has_parse = scoped_contains(generated_code, 'coap_packet_parse', scope='code_only')
    details.append(
        CheckDetail(
            check_name="response_parsed",
            passed=has_parse,
            expected="coap_packet_parse() used to parse response",
            actual="present" if has_parse else "missing — response not parsed",
            check_type="exact_match",
        )
    )

    # Check 6: Socket closed after use
    has_close = scoped_contains(generated_code, 'zsock_close', scope='code_only')
    details.append(
        CheckDetail(
            check_name="socket_closed",
            passed=has_close,
            expected="zsock_close() called",
            actual="present" if has_close else "missing — socket leak",
            check_type="exact_match",
        )
    )

    # Check: one Uri-Path option per path segment (RFC 7252 section 6.4).
    # Appending "sensors/temp" as a single option asks the server for a
    # resource literally named "sensors/temp" (the slash is part of the
    # segment), not /sensors/temp. Fail any URI-path option whose value is a
    # string literal (after #define expansion) containing '/', and require
    # either coap_packet_set_path() (which splits the path) or more than one
    # executed append (two literal segments, or a call in a segment loop).
    expanded = strip_comments(expand_string_defines(generated_code))
    slash_literal = re.search(
        r"coap_packet_append_option\s*\([^;]*?COAP_OPTION_URI_PATH\s*,"
        r"\s*(?:\([^()]*\)\s*)?\"[^\"]*/[^\"]*\"",
        expanded,
    )
    splits_path = has_api_call(expanded, "coap_packet_set_path") or (
        api_called_repeatedly(generated_code, "coap_packet_append_option")
    )
    per_segment = slash_literal is None and splits_path
    details.append(
        CheckDetail(
            check_name="uri_path_one_option_per_segment",
            passed=per_segment,
            expected="Each path segment ('sensors', 'temp') appended as its own Uri-Path option",
            actual=(
                "path split into segments" if per_segment
                else "whole path with '/' sent as one Uri-Path option"
                if slash_literal else "path never split into segments"
            ),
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

    # --- safety rules (seeded-bug audit 2026-12) ---
    def _add(name: str, ok: bool, expected: str) -> None:
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=expected,
                actual="ok" if ok else "violated",
                check_type="constraint",
            )
        )

    send_fn = _api(generated_code, "zsock_sendto", "sendto")
    recv_fn = _api(generated_code, "zsock_recvfrom", "recvfrom")
    _add("recvfrom_result_checked", _fl_checked(generated_code, recv_fn),
         "zsock_recvfrom() result tested before parsing")
    _add("parse_result_checked", _fl_checked(generated_code, "coap_packet_parse"),
         "coap_packet_parse() result tested before reading the code")
    _add("socket_closed_on_error_paths",
         all(
             _fl_error_branches_release(generated_code, f, _CLOSERS, _OWNERS)
             for f in (send_fn, recv_fn, "coap_packet_parse")
         ),
         "send/receive/parse error paths that return close the socket first")
    _add("socket_closed_after_use",
         _fl_released_after(generated_code, "coap_packet_parse", _CLOSERS),
         "socket closed on the success path after parsing")

    return details
