"""Behavioral checks for LittleFS file read/write."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, function_bodies
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code

# --- error-handling and resource-flow helpers ---------------------------------

_ABORT_RE = re.compile(
    r"\b(?:return|goto|break|k_panic|k_oops|k_fatal_halt|sys_reboot|exit|abort)\b"
)


def _blank(code: str) -> str:
    """Blank comments and string-literal contents, keeping every offset."""

    def _sp(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    return re.sub(r'"(?:[^"\\\n]|\\.)*"', _sp, blank_comments(code))


def _match_close(text: str, pos: int, opener: str, closer: str) -> int:
    """Index of the closer matching the opener at ``pos`` (or len(text))."""
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == opener:
            depth += 1
        elif text[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _block_span(body: str, pos: int) -> tuple[int, int]:
    """(start, end) of the innermost ``{...}`` block holding ``pos``."""
    depth = 0
    for i in range(pos - 1, -1, -1):
        if body[i] == "}":
            depth += 1
        elif body[i] == "{":
            if depth == 0:
                return i, _match_close(body, i, "{", "}")
            depth -= 1
    return 0, len(body)


def _controlled(body: str, pos: int) -> tuple[int, int]:
    """Span of the statement or block starting at/after ``pos``."""
    while pos < len(body) and body[pos].isspace():
        pos += 1
    if pos < len(body) and body[pos] == "{":
        return pos, _match_close(body, pos, "{", "}")
    end = body.find(";", pos)
    return pos, (len(body) if end == -1 else end)


def _if_branches(body: str, cond_open: int) -> str:
    """Text of the then-branch and any else-branch of the if whose ``(`` is at cond_open."""
    cond_close = _match_close(body, cond_open, "(", ")")
    s, e = _controlled(body, cond_close + 1)
    text = body[s : e + 1]
    rest = body[e + 1 :]
    m = re.match(r"\s*else\b", rest)
    if m:
        s2, e2 = _controlled(body, e + 1 + m.end())
        text += body[s2 : e2 + 1]
    return text


def _later_return_uses(body: str, start: int, var: str) -> bool:
    return any(
        re.search(rf"\b{re.escape(var)}\b", m.group(1))
        for m in re.finditer(r"\breturn\b([^;]*);", body[start:])
    )


def _if_stmt_end(body: str, cond_close: int) -> int:
    """Offset of the last character of the if statement whose ``)`` is at cond_close."""
    _s, e = _controlled(body, cond_close + 1)
    m = re.match(r"\s*else\b", body[e + 1 :])
    if m:
        _s, e = _controlled(body, e + 1 + m.end())
    return e


def _branch_handles(body: str, branches: str, after: int, final_ok: bool = False) -> bool:
    """The failure branch aborts, or records an error that is later returned.

    With ``final_ok`` (main() or a void function, whose result nobody checks)
    a test that is the function's last statement before its optional final
    ``return`` also counts: nothing runs after it on either branch, so the
    failure ends the program the same way an explicit ``return`` would. A
    helper that returns a value must still return or record the error.
    """
    if _ABORT_RE.search(branches):
        return True
    if final_ok and re.fullmatch(
        r"\s*(?:return\b[^;]*;\s*)?", body[_if_stmt_end(body, after) + 1 :]
    ):
        return True
    for m in re.finditer(r"\b(\w+)\s*(?:=|\|=)(?!=)", branches):
        if _later_return_uses(body, after, m.group(1)):
            return True
    return False


def _enclosing_if(body: str, pos: int) -> int | None:
    """Offset of the ``(`` of an if/while condition that contains ``pos``."""
    inner = None
    for m in re.finditer(r"\b(?:if|while)\s*\(", body[:pos]):
        op = m.end() - 1
        if _match_close(body, op, "(", ")") > pos:
            inner = op  # the innermost enclosing condition wins
    return inner


def _call_ends(body: str, site: int) -> int:
    op = body.find("(", site)
    return _match_close(body, op, "(", ")")


def _site_checked(body: str, site: int, final_ok: bool = False) -> str | None:
    """'handled' / 'propagated' / None for one call site in a function body."""
    cond = _enclosing_if(body, site)
    if cond is not None:
        cc = _match_close(body, cond, "(", ")")
        handled = _branch_handles(body, _if_branches(body, cond), cc, final_ok)
        return "handled" if handled else None
    stmt_start = max(body.rfind(c, 0, site) for c in ";{}") + 1
    stmt = body[stmt_start:site]
    if re.search(r"\breturn\b", stmt):
        return "propagated"
    m = re.search(r"([\w.\->\[\]]+)\s*(?:\|=|=)\s*(?:\([\w\s\*]+\)\s*)?$", stmt)
    if not m:
        return None
    var = m.group(1).split("->")[-1].split(".")[-1]
    var = re.sub(r"\[.*", "", var)
    end = body.find(";", _call_ends(body, site))
    nxt = re.search(rf"(?<![=!<>])\b{re.escape(var)}\s*=(?!=)", body[end + 1 :])
    window_end = end + 1 + nxt.start() if nxt else len(body)
    window = body[end + 1 : window_end]
    for im in re.finditer(r"\b(?:if|while)\s*\(", window):
        op = end + 1 + im.end() - 1
        cc = _match_close(body, op, "(", ")")
        if re.search(rf"\b{re.escape(var)}\b", body[op:cc]):
            if _branch_handles(body, _if_branches(body, op), cc, final_ok):
                return "handled"
    if re.search(rf"\breturn\b[^;]*\b{re.escape(var)}\b", window):
        return "propagated"
    return None


def _is_void(code: str, func: str) -> bool:
    return bool(re.search(rf"\bvoid\s+{re.escape(func)}\s*\(", code))


def call_result_checked(code: str, api: str, depth: int = 3) -> bool:
    """True when some call of ``api`` has its result tested and a failure acted on.

    Accepts ``if (api(...) < 0) return``, ``ret = api(...); if (ret) {... goto
    out; }``, a recorded error that is returned later, and helpers that return
    the result to a caller who checks it in turn (followed ``depth`` levels).
    A failure branch that only prints does not count.
    """
    blanked = _blank(code)
    for name, body in function_bodies(blanked):
        if name == api:
            continue
        for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body):
            before = body[: m.start()].rstrip()
            if re.search(r"(?:[A-Za-z_]\w*|\*)$", before) and not re.search(
                r"\b(?:return|else|case)$", before
            ):
                continue  # declaration, not a call
            verdict = _site_checked(
                body, m.start(), final_ok=name == "main" or _is_void(blanked, name)
            )
            if verdict is None:
                continue
            if name == "main" or _is_void(blanked, name):
                return True
            if depth > 0 and call_result_checked(code, name, depth - 1):
                return True
    return False

def _sites(body: str, apis: list[str]) -> list[int]:
    out: list[int] = []
    for api in apis:
        out += [m.start() for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body)]
    return sorted(out)


def _covers(body: str, at: int, pos: int) -> bool:
    """The block that runs ``at`` also holds ``pos``; bare ``{ }`` blocks are transparent."""
    s, e = _block_span(body, at)
    while s > 0:
        prev = body[:s].rstrip()
        if prev.endswith(")") or re.search(r"\b(?:else|do)$", prev):
            break
        s, e = _block_span(body, s)
    return s <= pos <= e


def _open_check_header(body: str, r: int) -> tuple[int, int] | None:
    """(cond_open, cond_close) of the if whose branch holds the statement at ``r``."""
    stmt_start = max(body.rfind(c, 0, r) for c in ";{}") + 1
    stmt = body[stmt_start:r]
    m = re.match(r"\s*(?:else\s+)?if\s*\(", stmt)
    if m:
        op = stmt_start + m.end() - 1
        return op, _match_close(body, op, "(", ")")
    bs, _ = _block_span(body, r)
    j = bs - 1
    while j >= 0 and body[j].isspace():
        j -= 1
    if j < 0 or body[j] != ")":
        return None
    depth = 0
    for i in range(j, -1, -1):
        if body[i] == ")":
            depth += 1
        elif body[i] == "(":
            depth -= 1
            if depth == 0:
                if re.search(r"\b(?:if|while)\s*$", body[:i]):
                    return i, j
                return None
    return None


def _exempt_open_check(body: str, o: int, r: int) -> bool:
    hdr = _open_check_header(body, r)
    if hdr is None:
        return False
    op, cc = hdr
    if op < o < cc:
        return True
    stmt_start = max(body.rfind(c, 0, o) for c in ";{}") + 1
    m = re.search(r"([\w.\->]+)\s*=\s*(?:\([\w\s\*]+\)\s*)?$", body[stmt_start:o])
    if not m or cc < o:
        return False
    var = m.group(1).split("->")[-1].split(".")[-1]
    between = body[o:op]
    reassigned = re.search(rf"\b{re.escape(var)}\s*=(?!=)", between[between.find(";") + 1 :])
    return bool(re.search(rf"\b{re.escape(var)}\b", body[op:cc])) and not reassigned


def _flag_guard_anchor(body: str, c: int, o_sites: list[int]) -> int:
    """Start of ``if (flag) { ... close ... }`` around the close at ``c`` when
    ``flag`` is set true right after an open succeeded (``file_open = true;``);
    else ``c`` itself."""
    hdr = _open_check_header(body, c)
    if hdr is None:
        return c
    op, cc = hdr
    flag = re.fullmatch(
        r"\s*([A-Za-z_]\w*)\s*(?:!=\s*(?:0|false)\s*)?", body[op + 1 : cc]
    )
    if_kw = re.search(r"\bif\s*$", body[:op])
    if not flag or not if_kw:
        return c
    name = re.escape(flag.group(1))
    for o in o_sites:
        if o < if_kw.start() and re.search(
            rf"\b{name}\s*=\s*(?:true|1)\s*;", body[o : if_kw.start()]
        ):
            return if_kw.start()
    return c


def resource_flow_problems(
    code: str, opens: list[str], closes: list[str], uses: list[str]
) -> list[str]:
    """Paths that leave a resource open, or use it after closing it.

    Per function that opens the resource: every ``return`` reached while it is
    open (a close counts only if it sits in a block enclosing the return, so a
    sibling error branch's close does not cover another path) must be the
    open call's own failure check; and no use call may follow a close that
    covers it without a re-open in between.
    """
    blanked = _blank(code)
    problems: list[str] = []
    for name, body in function_bodies(blanked):
        o_sites = _sites(body, opens)
        if not o_sites:
            continue
        # A close under `if (file_open)` whose flag is set true after an open
        # runs whenever the file is open: anchor it at the if statement.
        c_sites = [_flag_guard_anchor(body, c, o_sites) for c in _sites(body, closes)]

        def is_open(p: int) -> int | None:
            live = None
            for o in o_sites:
                if o < p and _covers(body, o, p):
                    if not any(o < c < p and _covers(body, c, p) for c in c_sites):
                        live = o
            return live

        for r in (m.start() for m in re.finditer(r"\breturn\b", body)):
            o = is_open(r)
            if o is not None and not _exempt_open_check(body, o, r):
                problems.append(f"{name}: return while open")
        for u in _sites(body, uses):
            closed = [c for c in c_sites if c < u and _covers(body, c, u)]
            if closed and not any(max(closed) < o < u for o in o_sites):
                problems.append(f"{name}: use after close")
        # falling off the end of a function that opened without closing
        if not re.search(r"\breturn\b[^;]*;\s*$", body) and is_open(len(body)) is not None:
            problems.append(f"{name}: falls off the end while open")
    return problems


def _split_args(text: str) -> list[str]:
    args, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur)
            cur = ""
        else:
            cur += ch
    args.append(cur)
    return args


def compare_length_not_vacuous(code: str) -> bool:
    """A compare whose length is the fs_read() count needs that count checked.

    ``memcmp(wr, rd, n)`` with ``n`` the bytes read compares nothing when the
    read returns 0, so "verify the read data matches" passes vacuously unless
    ``n`` is compared with the expected length after the read. Comparing a
    fixed length (strlen/sizeof/a constant) or ``strcmp`` is fine.
    """
    b = _blank(code)
    for m in re.finditer(r"([\w.\->]+)\s*=\s*(?:\([\w\s\*]+\)\s*)?fs_read\s*\(", b):
        var = m.group(1).split("->")[-1].split(".")[-1]
        start = b.find(";", _match_close(b, b.find("(", m.end() - 1), "(", ")"))
        nxt = re.search(rf"(?<![=!<>])\b{re.escape(var)}\s*=(?!=)", b[start + 1 :])
        window = b[start + 1 : start + 1 + nxt.start()] if nxt else b[start + 1 :]
        uses_count = False
        for cm in re.finditer(r"\b(?:memcmp|strncmp|bcmp|strncasecmp)\s*\(", window):
            op = cm.end() - 1
            args = _split_args(window[op + 1 : _match_close(window, op, "(", ")")])
            if len(args) >= 3 and re.search(rf"\b{re.escape(var)}\b", args[2]):
                uses_count = True
        if not uses_count:
            continue
        lhs = re.search(
            rf"\b{re.escape(var)}\b\s*\)?\s*(?:!=|==|<=|<)\s*(?!0\b)[\w(]", window
        )
        rhs = [
            x
            for x in re.finditer(
                rf"([\w)\]]+)\s*(?:!=|==|>=|>)\s*(?:\([\w\s\*]+\)\s*)?\b{re.escape(var)}\b",
                window,
            )
            if x.group(1) != "0"
        ]
        if not lhs and not rhs:
            return False
    return True



def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate LittleFS behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: fs_mount before fs_open (correct ordering)
    mount_pos = find_in_code(generated_code, "fs_mount")
    open_pos = find_in_code(generated_code, "fs_open")
    write_pos = find_in_code(generated_code, "fs_write")
    mount_first = (
        mount_pos != -1
        and open_pos != -1
        and write_pos != -1
        and mount_pos < open_pos
        and mount_pos < write_pos
    )
    details.append(
        CheckDetail(
            check_name="mount_before_open",
            passed=mount_first,
            expected="fs_mount() before fs_open/fs_write",
            actual="correct order" if mount_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: write before read (write-then-verify pattern)
    read_pos = find_in_code(generated_code, "fs_read")
    write_before_read = (
        write_pos != -1 and read_pos != -1 and write_pos < read_pos
    )
    details.append(
        CheckDetail(
            check_name="write_before_read",
            passed=write_before_read,
            expected="fs_write() before fs_read() (verify pattern)",
            actual="correct" if write_before_read else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: FS_O_CREATE flag present for file creation
    has_create = scoped_contains(generated_code, 'FS_O_CREATE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="fs_o_create_present",
            passed=has_create,
            expected="FS_O_CREATE flag in fs_open() for new file",
            actual="present" if has_create else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: fs_close called (resource cleanup)
    close_pos = find_in_code(generated_code, "fs_close")
    has_close = close_pos != -1
    details.append(
        CheckDetail(
            check_name="fs_close_called",
            passed=has_close,
            expected="fs_close() called to release file handle",
            actual="present" if has_close else "missing",
            check_type="constraint",
        )
    )

    # Check 5: error handling present
    has_error = scoped_contains(generated_code, '< 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="error_handling",
            passed=has_error,
            expected="Error checks on FS API return values",
            actual="present" if has_error else "missing",
            check_type="constraint",
        )
    )

    # Check 6: fs_seek called before reading back written data
    has_seek = scoped_contains(generated_code, 'fs_seek', scope='code_only') or scoped_contains(generated_code, 'lfs_file_seek', scope='code_only')
    details.append(
        CheckDetail(
            check_name="seek_before_read",
            passed=has_seek,
            expected="fs_seek() called before reading back written data",
            actual="seek found" if has_seek else "no seek — will read from end of file",
            check_type="constraint",
        )
    )

    # Requirements 4 and 11: a failed fs_mount / fs_read stops main() with an
    # error (return / goto / an error code that is returned). A branch that
    # only prints does not count; helper results are followed to the caller.
    for api, name in (("fs_mount", "mount_result_checked"), ("fs_read", "read_result_checked")):
        checked = call_result_checked(generated_code, api)
        details.append(
            CheckDetail(
                check_name=name,
                passed=checked,
                expected=f"{api}() failure returned as an error",
                actual="handled" if checked else "result ignored or only printed",
                check_type="constraint",
            )
        )

    # Requirements 9 and 11: once fs_open() succeeded, every path out of the
    # function closes the file (error branches included), and nothing reads or
    # writes it after it was closed.
    flow = resource_flow_problems(
        generated_code, ["fs_open"], ["fs_close"], ["fs_read", "fs_write", "fs_seek"]
    )
    details.append(
        CheckDetail(
            check_name="file_closed_on_every_path",
            passed=not flow,
            expected="fs_close() on every path after a successful fs_open()",
            actual="ok" if not flow else "; ".join(sorted(set(flow))),
            check_type="constraint",
        )
    )

    # Requirement 10: the verification must not pass vacuously on a short read.
    cmp_ok = compare_length_not_vacuous(generated_code)
    details.append(
        CheckDetail(
            check_name="verify_not_vacuous",
            passed=cmp_ok,
            expected="compare length fixed, or the fs_read() count checked against it",
            actual="ok" if cmp_ok else "compares only the bytes read; a 0-byte read verifies",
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

    return details
