"""Behavioral checks for TCP client with connection retry."""

import re

from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains, strip_comments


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


def _closed_after(code: str, api: str) -> bool:
    """The function that calls ``api`` closes a socket somewhere after the call."""
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    for site in _fl_sites(b, api):
        fn = _fl_enclosing(funcs, site)
        end = fn[2] if fn else len(b)
        if any(re.search(rf"\b{c}\s*\(", b[site + 1:end]) for c in _CLOSERS):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate TCP retry behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Retry loop exists (for or while loop with connect inside)
    has_loop = (
        (scoped_contains(generated_code, 'for', scope='code_only') or scoped_contains(generated_code, 'while', scope='code_only'))
        and scoped_contains(generated_code, 'zsock_connect', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="retry_loop_present",
            passed=has_loop,
            expected="Loop containing zsock_connect() for retry logic",
            actual="present" if has_loop else "missing — no retry loop",
            check_type="constraint",
        )
    )

    # Check 2: Bounded retry (not infinite) — MAX_RETRIES or numeric bound
    has_bound = (
        scoped_contains(generated_code, 'MAX_RETRIES', scope='code_only')
        or scoped_contains(generated_code, 'max_retries', scope='code_only')
        or scoped_contains(generated_code, '<= 3', scope='code_only')
        or scoped_contains(generated_code, '< 3', scope='code_only')
        or scoped_contains(generated_code, '<= MAX', scope='code_only')
        or scoped_contains(generated_code, 'attempt <', scope='code_only')
        or scoped_contains(generated_code, 'retries <', scope='code_only')
        or scoped_contains(generated_code, 'retry <', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="bounded_retry",
            passed=has_bound,
            expected="Retry limited by MAX_RETRIES or numeric bound (not infinite)",
            actual="present" if has_bound else "missing — may be infinite retry",
            check_type="constraint",
        )
    )

    # Check 3: Exponential backoff (delay doubles: *2 or <<1 or 2* pattern)
    # Any variable name (delay, delay_s, backoff_ms...) and any doubling idiom
    # in code: x *= 2, x <<= 1, x = x * 2 / 2 * x / x << 1 / x + x, or a
    # 1 << attempt shift. The word "backoff" in a comment is not doubling.
    backoff_code = _fl_blank(generated_code)
    has_backoff = bool(
        re.search(r"\b\w+\s*\*=\s*2[uUlL]*\b|\b\w+\s*<<=\s*1[uUlL]*\b", backoff_code)
        or re.search(
            r"\b(\w+)\s*=\s*\(?\s*(?:\1\s*\*\s*2|2[uUlL]*\s*\*\s*\1|\1\s*<<\s*1|\1\s*\+\s*\1)\b",
            backoff_code,
        )
        or re.search(r"\b1[uUlL]*\s*<<\s*\(?\s*[A-Za-z_]\w*", backoff_code)
    )
    details.append(
        CheckDetail(
            check_name="exponential_backoff",
            passed=has_backoff,
            expected="Exponential backoff: delay doubles each retry",
            actual="present" if has_backoff else "missing — no exponential growth",
            check_type="constraint",
        )
    )

    # Check 4: k_sleep used for delay (not busy-wait)
    has_sleep = scoped_contains(generated_code, 'k_sleep', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sleep_between_retries",
            passed=has_sleep,
            expected="k_sleep() used for delay between retries",
            actual="present" if has_sleep else "missing — no sleep/delay between retries",
            check_type="exact_match",
        )
    )

    # Check 5: TCP socket type (SOCK_STREAM not SOCK_DGRAM)
    has_stream = scoped_contains(generated_code, 'SOCK_STREAM', scope='code_only')
    has_dgram = scoped_contains(generated_code, 'SOCK_DGRAM', scope='code_only')
    details.append(
        CheckDetail(
            check_name="tcp_socket_type",
            passed=has_stream and not has_dgram,
            expected="SOCK_STREAM for TCP (not SOCK_DGRAM)",
            actual=f"SOCK_STREAM={has_stream}, SOCK_DGRAM={has_dgram}",
            check_type="constraint",
        )
    )

    # Check 6: Connect return value checked
    has_connect_check = scoped_contains(generated_code, 'zsock_connect', scope='code_only') and (
        scoped_contains(generated_code, '== 0', scope='code_only') or scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="connect_return_checked",
            passed=has_connect_check,
            expected="zsock_connect() return value checked",
            actual="present" if has_connect_check else "missing — return value ignored",
            check_type="constraint",
        )
    )

    # Check 7: Socket cleanup present (close after all retries fail, or recreate per retry)
    has_close_in_retry = bool(re.search(
        r'(zsock_close|close)\s*\([^)]*\).*zsock_connect',
        generated_code,
        re.DOTALL,
    )) or bool(re.search(
        r'zsock_connect.*?(zsock_close|close)\s*\([^)]*\).*zsock_socket',
        generated_code,
        re.DOTALL,
    ))
    # Also accept: socket closed on final failure (cleanup path)
    has_close_on_fail = bool(re.search(
        r'zsock_close|close\s*\(\s*sock', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="socket_cleanup_on_failure",
            passed=has_close_in_retry or has_close_on_fail,
            expected="Socket closed on failure path (recreate per retry or cleanup after all retries fail)",
            actual="present" if (has_close_in_retry or has_close_on_fail) else "missing — socket leaked on failure",
            check_type="constraint",
        )
    )

    # Check 8: the prompt asks to check errno for ECONNREFUSED on a failed
    # connect. Printing errno is not checking it: require a comparison or a
    # switch case on ECONNREFUSED in code (comments and strings excluded).
    code_no_comments = strip_comments(generated_code)
    checks_refused = bool(re.search(
        r"(?:==|!=)\s*ECONNREFUSED\b|\bECONNREFUSED\s*(?:==|!=)"
        r"|\bcase\s+ECONNREFUSED\s*:",
        code_no_comments,
    ))
    details.append(
        CheckDetail(
            check_name="econnrefused_checked",
            passed=checks_refused,
            expected="errno compared against ECONNREFUSED after a failed zsock_connect()",
            actual="present" if checks_refused else "missing — errno never checked for ECONNREFUSED",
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

    conn_fn = _api(generated_code, "zsock_connect", "connect")
    send_fn = _api(generated_code, "zsock_send", "send", "zsock_sendto", "sendto")
    _add("failed_connect_socket_closed", _closed_after(generated_code, conn_fn),
         "a socket whose connect failed is closed inside connect_with_retry()")
    _add("connect_with_retry_result_checked",
         _fl_checked(generated_code, "connect_with_retry"),
         "main() tests connect_with_retry()'s result before using the socket")
    _add("socket_closed_after_send",
         _fl_released_after(generated_code, send_fn, _CLOSERS),
         "main() closes the socket after sending")

    return details
