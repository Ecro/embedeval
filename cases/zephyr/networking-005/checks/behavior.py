"""Behavioral checks for HTTP client with TLS."""

from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import strip_comments

import re

# Kernel time constants a millisecond timeout is commonly built from.
_TIME_CONSTANTS = {"MSEC_PER_SEC": 1000, "USEC_PER_MSEC": 1000}
_FOREVER = ("SYS_FOREVER_MS", "K_FOREVER")


def _call_args(code: str, api: str) -> list[list[str]]:
    """Top-level argument lists of every ``api(...)`` call in ``code``."""
    calls = []
    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", code):
        depth, args, cur = 1, [], ""
        for ch in code[m.end():]:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    break
            if ch == "," and depth == 1:
                args.append(cur.strip())
                cur = ""
            else:
                cur += ch
        calls.append(args)
    return calls


def _eval_ms(code: str, expr: str, depth: int = 4) -> int | None:
    """Integer value of a timeout expression, resolving #defines and
    ``const`` integer variables; None if it cannot be resolved."""
    def ident(m: "re.Match[str]") -> str:
        name = m.group(0)
        if name in _TIME_CONSTANTS:
            return str(_TIME_CONSTANTS[name])
        d = re.search(rf"#define\s+{name}\s+([^\n]+)", code) or re.search(
            rf"\b(?:const\s+)?(?:u?int\d*_t|int|long|unsigned)\s+{name}\s*=\s*([^;]+);", code
        )
        if d and depth > 0:
            v = _eval_ms(code, d.group(1), depth - 1)
            if v is not None:
                return f"({v})"
        return name

    expr = re.sub(r"\b[A-Za-z_]\w*\b", ident, expr)
    expr = re.sub(r"(?<=\d)[uUlL]+\b", "", expr)
    if not re.fullmatch(r"[\d\s+\-*/()]+", expr) or "**" in expr:
        return None
    try:
        return int(eval(expr, {"__builtins__": {}}))  # digits/operators only
    except Exception:
        return None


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


def _tls_opts_before_connect(code: str) -> bool:
    """Both TLS socket options are set before zsock_connect()."""
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    conn = _fl_sites(b, "zsock_connect") or _fl_sites(b, "connect")
    if not conn:
        return False
    opts = []
    for name in ("zsock_setsockopt", "setsockopt"):
        for s in _fl_sites(b, name):
            args = b[s: _fl_close(b, b.index("(", s))]
            opts += [(o, s) for o in ("TLS_SEC_TAG_LIST", "TLS_HOSTNAME") if o in args]
    if {o for o, _s in opts} != {"TLS_SEC_TAG_LIST", "TLS_HOSTNAME"}:
        return False
    fn = _fl_enclosing(funcs, conn[0])
    if fn and all(_fl_enclosing(funcs, s) == fn for _o, s in opts):
        return all(s < conn[0] for _o, s in opts)
    return ordered_in_call_flow(
        code, ["zsock_setsockopt", "setsockopt"], ["zsock_connect", "connect"]
    )


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate HTTPS client behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: TLS credential registered BEFORE socket connect
    cred_pos = find_in_code(generated_code, "tls_credential_add")
    connect_pos = find_in_code(generated_code, "zsock_connect")
    cred_before_connect = (
        cred_pos != -1 and connect_pos != -1 and cred_pos < connect_pos
    )
    details.append(
        CheckDetail(
            check_name="credential_before_connect",
            passed=cred_before_connect,
            expected="tls_credential_add() called before zsock_connect()",
            actual="correct" if cred_before_connect else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: TLS socket (not plain TCP)
    has_tls = (
        scoped_contains(generated_code, 'IPPROTO_TLS_1_2', scope='code_only')
        or scoped_contains(generated_code, 'IPPROTO_TLS_1_3', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="tls_socket_used",
            passed=has_tls,
            expected="TLS socket protocol (IPPROTO_TLS_1_2/1_3) used",
            actual="present" if has_tls else "missing — HTTP without TLS",
            check_type="exact_match",
        )
    )

    # Check 3: Security tag set on socket (links cert to socket)
    has_sec_tag = scoped_contains(generated_code, 'TLS_SEC_TAG_LIST', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sec_tag_set_on_socket",
            passed=has_sec_tag,
            expected="TLS_SEC_TAG_LIST setsockopt applied to socket",
            actual="present" if has_sec_tag else "missing — cert not linked to socket",
            check_type="exact_match",
        )
    )

    # Check 4: Response callback defined and assigned
    has_response_cb = (
        scoped_contains(generated_code, 'response', scope='code_only')
        and (scoped_contains(generated_code, 'HTTP_DATA_FINAL', scope='code_only') or scoped_contains(generated_code, 'data_len', scope='code_only')
             or scoped_contains(generated_code, 'http_status', scope='code_only') or scoped_contains(generated_code, 'response_cb', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="response_callback_defined",
            passed=has_response_cb,
            expected="HTTP response callback defined and assigned",
            actual="present" if has_response_cb else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Timeout specified in http_client_req (not 0, negative or
    # forever). The third argument is a millisecond count in Zephyr 4.1;
    # resolve #defines / const ints / MSEC_PER_SEC (``5 * MSEC_PER_SEC``).
    # An expression that cannot be resolved (runtime variable) is accepted
    # unless it names a forever constant.
    code_nc = strip_comments(generated_code)
    timeout_args = [a[2] for a in _call_args(code_nc, "http_client_req") if len(a) >= 3]
    timeout_vals = [_eval_ms(code_nc, a) for a in timeout_args]
    has_timeout = bool(timeout_args) and all(
        (v is not None and v > 0)
        or (v is None and not any(f in a for f in _FOREVER))
        for a, v in zip(timeout_args, timeout_vals)
    )
    details.append(
        CheckDetail(
            check_name="request_timeout_set",
            passed=has_timeout,
            expected="Non-zero timeout passed to http_client_req()",
            actual=(
                f"timeout args {timeout_args} -> {timeout_vals}"
                if has_timeout
                else f"bad/missing timeout {timeout_args} -> {timeout_vals} — may block forever"
            ),
            check_type="constraint",
        )
    )

    # Check 6: Port 443 used (HTTPS standard port)
    has_port_443 = scoped_contains(generated_code, '443', scope='code_only')
    details.append(
        CheckDetail(
            check_name="https_port_443",
            passed=has_port_443,
            expected="Port 443 used for HTTPS",
            actual="present" if has_port_443 else "missing — wrong port for HTTPS",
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

    conn_fn = _api(generated_code, "zsock_connect", "connect")
    _add("credential_add_result_checked", _fl_checked(generated_code, "tls_credential_add"),
         "tls_credential_add() result tested")
    _add("connect_result_checked", _fl_checked(generated_code, conn_fn),
         "zsock_connect() result tested before the request")
    _add("tls_options_before_connect", _tls_opts_before_connect(generated_code),
         "TLS_SEC_TAG_LIST and TLS_HOSTNAME set before zsock_connect()")
    _add("socket_closed_after_request",
         _fl_released_after(generated_code, "http_client_req", _CLOSERS),
         "socket closed after http_client_req() on the normal path")

    return details
