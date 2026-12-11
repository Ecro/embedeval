"""Behavioral checks for TCP server with buffer overflow protection."""

import re

from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains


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

def _fl_lhs(code: str, func: str) -> str | None:
    """Variable the first call of ``func`` is assigned to."""
    b = _fl_blank(code)
    for site in _fl_sites(b, func):
        lead = b[_fl_stmt_start(b, site):site]
        a = re.search(r"\b(\w+)\s*=\s*(?:\(\s*[\w\s\*]+\)\s*)?$", lead)
        if a:
            return a.group(1)
    return None

_FL_NEG_TEST = re.compile(r"<\s*0\b|<=\s*0\b|==\s*-\s*1\b|<\s*1\b|\b0\s*>|\b0\s*>=|-\s*1\s*==")

def _fl_tests_negative(code: str, func: str) -> bool:
    """Some test of ``func``'s result catches a negative (error) value."""
    for _site, uses in _fl_uses(code, func):
        for kind, info in uses:
            if kind == "cond" and _FL_NEG_TEST.search(info["cond"]):
                return True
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
    """Validate TCP server safety and correctness behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Null-terminate received data — must be buf[len] = '\0' pattern
    # (not just any occurrence of \0 in the source)
    has_null_term = bool(re.search(
        r'\w+\s*\[\s*\w+\s*\]\s*=\s*[\'\"]\\0[\'\"]', generated_code
    )) or bool(re.search(
        r'\w+\s*\[\s*\w+\s*\]\s*=\s*0\s*;', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="null_terminate_received",
            passed=has_null_term,
            expected="Received buffer null-terminated after recv",
            actual="present" if has_null_term else "missing — string operations on unterminated buffer",
            check_type="constraint",
        )
    )

    # Check 2: Error check on recv return (< 0 or <= 0)
    has_recv_err = scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '<= 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="recv_error_check",
            passed=has_recv_err,
            expected="zsock_recv return value checked for error (< 0)",
            actual="present" if has_recv_err else "missing — recv errors ignored",
            check_type="constraint",
        )
    )

    # Check 3: Connection-closed check (ret == 0) — on the variable that holds
    # the zsock_recv()/recv() result, whatever it is called.
    has_closed_check = _recv_zero_checked(generated_code)
    details.append(
        CheckDetail(
            check_name="connection_closed_check",
            passed=has_closed_check,
            expected="recv return value == 0 handled (connection closed)",
            actual="present" if has_closed_check else "missing — closed connection not detected",
            check_type="constraint",
        )
    )

    # Check 4: recv size is strictly less than buffer (sizeof - 1 pattern)
    # Catches the CWE-120 pattern where recv fills entire buffer with no room for '\0'
    has_minus_one = scoped_contains(generated_code, 'sizeof(recv_buf) - 1', scope='code_only') or scoped_contains(generated_code, 'RECV_BUF_SIZE - 1', scope='code_only')
    details.append(
        CheckDetail(
            check_name="recv_minus_one_for_null",
            passed=has_minus_one,
            expected="recv size is sizeof(buf) - 1 to leave room for null terminator",
            actual="present" if has_minus_one else "missing — may overwrite null byte position",
            check_type="constraint",
        )
    )

    # Check 5: Both sockets closed (resource cleanup)
    close_count = generated_code.count("zsock_close(")
    details.append(
        CheckDetail(
            check_name="both_sockets_closed",
            passed=close_count >= 2,
            expected="Both server and client sockets closed",
            actual=f"{close_count} zsock_close() calls found",
            check_type="constraint",
        )
    )

    # Check 6: No POSIX recv() — should use zsock_recv
    uses_posix_recv = scoped_contains(generated_code, ' recv(', scope='code_only') and "zsock_recv" not in generated_code
    details.append(
        CheckDetail(
            check_name="uses_zsock_recv",
            passed=not uses_posix_recv,
            expected="zsock_recv() used (Zephyr API)",
            actual="correct" if not uses_posix_recv else "POSIX recv() used — not portable in Zephyr",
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

    sock_fn = _api(generated_code, "zsock_socket", "socket")
    bind_fn = _api(generated_code, "zsock_bind", "bind")
    acc_fn = _api(generated_code, "zsock_accept", "accept")
    recv_fn = _api(generated_code, "zsock_recv", "recv", "zsock_recvfrom", "recvfrom")
    _add("recv_error_checked", _fl_tests_negative(generated_code, recv_fn),
         "zsock_recv() result tested for < 0 before indexing the buffer")
    _add("bind_result_checked", _fl_checked(generated_code, bind_fn),
         "zsock_bind() result tested")
    _add("accept_result_checked", _fl_checked(generated_code, acc_fn),
         "zsock_accept() result tested before receiving")
    client_var = _fl_lhs(generated_code, acc_fn)
    server_var = _fl_lhs(generated_code, sock_fn)
    _add("client_socket_closed",
         bool(client_var) and _fl_released_after(generated_code, recv_fn, _CLOSERS, arg=client_var),
         "client socket closed after the receive")
    _add("server_socket_closed",
         bool(server_var) and _fl_released_after(generated_code, recv_fn, _CLOSERS, arg=server_var),
         "server socket closed after the receive")

    return details


def _recv_zero_checked(code: str) -> bool:
    """The zsock_recv()/recv() result is tested against 0 before it is reused.

    The result variable is taken from the assignment (``received =
    zsock_recv(...)``), whatever it is called; ``x == 0``, ``0 == x`` and
    ``!x`` count when they appear after the call and before ``x`` is
    reassigned, inside the same function.
    """
    src = _fl_blank(code)
    funcs = _fl_functions(src)
    assign = re.compile(
        r"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?(?:zsock_)?recv\s*\("
    )
    for m in assign.finditer(src):
        v = re.escape(m.group(1))
        func = _fl_enclosing(funcs, m.start())
        end = func[2] if func else len(src)
        after = _fl_close(src, m.end() - 1) + 1
        event = re.compile(
            rf"(?P<test>\b{v}\s*==\s*0\b|\b0\s*==\s*{v}\b|!\s*{v}\b(?!\s*(?:=|->|\.|\[)))"
            rf"|(?P<reassign>(?<![=!<>])\b{v}\s*=(?!=))"
        )
        hit = event.search(src, after, end)
        if hit and hit.group("test"):
            return True
    return False
