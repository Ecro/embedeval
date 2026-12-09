"""Behavioral checks for linux-userspace-006 (spidev UAPI discipline)."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    has_api_call,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import expand_string_defines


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

def _fl_all_checked(code: str, func: str, depth: int = 2) -> bool:
    """Every call of ``func`` has its result tested (or propagated to a test)."""
    sites = _fl_uses(code, func)
    return bool(sites) and all(_fl_site_checked(code, u, depth) for _s, u in sites)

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

_FL_NEG_TEST = re.compile(r"<\s*0\b|<=\s*0\b|==\s*-\s*1\b|<\s*1\b|\b0\s*>|\b0\s*>=|-\s*1\s*==")

_FL_ZERO = {"", "0", "(0)", "EXIT_SUCCESS", "false"}

def _fl_value_before(b: str, fn: tuple, var: str, pos: int) -> str | None:
    """Right-hand side of the last assignment to ``var`` before ``pos``."""
    last = None
    for m in re.finditer(rf"\b{re.escape(var)}\s*=\s*([^;=][^;]*);", b[fn[1]:pos]):
        last = m.group(1).strip()
    return last

def _fl_status_ok(b: str, fn: tuple, expr: str, pos: int) -> bool:
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    if expr in _FL_ZERO:
        return False
    if re.fullmatch(r"\w+", expr) and not re.fullmatch(r"-?\d+|[A-Z_][A-Z0-9_]*", expr):
        val = _fl_value_before(b, fn, expr, pos)
        if val is not None and val.strip("() ") in _FL_ZERO:
            return False
    return True

def _fl_error_status_nonzero(code: str, func: str) -> bool:
    """A failed ``func`` (negative result) never ends in a 0 exit/return value.

    Follows `goto label` to the first return after the label and, when the
    returned value is a variable, takes the value it last held before the
    failing branch.
    """
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    ret_re = re.compile(r"\b(?:return|exit|_exit)\b\s*([^;]*);")
    for site, uses in _fl_uses(code, func):
        fn = _fl_enclosing(funcs, site)
        if not fn:
            continue
        for kind, info in uses:
            if kind != "cond" or not _FL_NEG_TEST.search(info["cond"]):
                continue
            s, e = info["then"]
            text = b[s:e]
            for r in ret_re.finditer(text):
                if not _fl_status_ok(b, fn, r.group(1), s + r.start()):
                    return False
            g = re.search(r"\bgoto\s+(\w+)", text)
            if g and not ret_re.search(text[: g.start()]):
                lab = re.search(rf"\b{re.escape(g.group(1))}\s*:(?!:)", b[fn[1]:fn[2]])
                if lab:
                    r = ret_re.search(b, fn[1] + lab.end(), fn[2])
                    if r:
                        # value as it stood at the goto
                        expr = r.group(1).strip()
                        inner = re.fullmatch(r"\(?\s*(\w+)\s*\)?", expr)
                        if inner and not re.fullmatch(r"-?\d+|[A-Z_][A-Z0-9_]*", inner.group(1)):
                            val = _fl_value_before(b, fn, inner.group(1), s + g.start())
                            if val is not None and val.strip("() ") in _FL_ZERO:
                                return False
                        elif expr.strip("() ") in _FL_ZERO:
                            return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # 1. Opens /dev/spidev0.0 with O_RDWR.
    # `#define SPI_DEVICE "/dev/spidev0.0"` + open(SPI_DEVICE, O_RDWR) is the
    # same call; inline string macros before matching the literal.
    expanded = expand_string_defines(stripped)
    has_open_rdwr = bool(
        re.search(
            r'open\s*\(\s*"/dev/spidev0\.0"\s*,\s*O_RDWR\b',
            expanded,
        )
    )
    details.append(
        CheckDetail(
            check_name="open_spidev0_0_rdwr",
            passed=has_open_rdwr,
            expected='open("/dev/spidev0.0", O_RDWR)',
            actual="present" if has_open_rdwr else "missing",
            check_type="constraint",
        )
    )

    # 2. SPI_IOC_WR_MODE ioctl (sets mode BEFORE transfer).
    has_wr_mode = bool(
        re.search(r"SPI_IOC_WR_MODE\b", stripped)
    )
    details.append(
        CheckDetail(
            check_name="spi_ioc_wr_mode_used",
            passed=has_wr_mode,
            expected="SPI_IOC_WR_MODE ioctl (configure mode)",
            actual="present" if has_wr_mode else "missing",
            check_type="constraint",
        )
    )

    # 3. SPI_IOC_WR_BITS_PER_WORD.
    has_bpw = bool(re.search(r"SPI_IOC_WR_BITS_PER_WORD\b", stripped))
    details.append(
        CheckDetail(
            check_name="spi_ioc_wr_bits_per_word_used",
            passed=has_bpw,
            expected="SPI_IOC_WR_BITS_PER_WORD ioctl",
            actual="present" if has_bpw else "missing",
            check_type="constraint",
        )
    )

    # 4. SPI_IOC_WR_MAX_SPEED_HZ.
    has_speed = bool(re.search(r"SPI_IOC_WR_MAX_SPEED_HZ\b", stripped))
    details.append(
        CheckDetail(
            check_name="spi_ioc_wr_max_speed_hz_used",
            passed=has_speed,
            expected="SPI_IOC_WR_MAX_SPEED_HZ ioctl",
            actual="present" if has_speed else "missing",
            check_type="constraint",
        )
    )

    # 5. struct spi_ioc_transfer declared.
    has_struct = "struct spi_ioc_transfer" in stripped
    details.append(
        CheckDetail(
            check_name="spi_ioc_transfer_struct_used",
            passed=has_struct,
            expected="struct spi_ioc_transfer declared",
            actual="present" if has_struct else "missing",
            check_type="constraint",
        )
    )

    # 6. tx_buf AND rx_buf cast to (unsigned long).
    tx_cast_ok = bool(
        re.search(r"\.tx_buf\s*=\s*\(\s*unsigned\s+long\s*\)", stripped)
    )
    rx_cast_ok = bool(
        re.search(r"\.rx_buf\s*=\s*\(\s*unsigned\s+long\s*\)", stripped)
    )
    details.append(
        CheckDetail(
            check_name="tx_rx_buf_cast_to_unsigned_long",
            passed=tx_cast_ok and rx_cast_ok,
            expected="both .tx_buf and .rx_buf assigned via (unsigned long) cast",
            actual=f"tx_cast={tx_cast_ok}, rx_cast={rx_cast_ok}",
            check_type="constraint",
        )
    )

    # 7. SPI_IOC_MESSAGE(1) — NOT SPI_IOC_MESSAGE(0).
    has_msg_1 = bool(re.search(r"SPI_IOC_MESSAGE\s*\(\s*1\s*\)", stripped))
    has_msg_0 = bool(re.search(r"SPI_IOC_MESSAGE\s*\(\s*0\s*\)", stripped))
    details.append(
        CheckDetail(
            check_name="spi_ioc_message_nonzero_count",
            passed=has_msg_1 and not has_msg_0,
            expected="SPI_IOC_MESSAGE(1) for a single-transfer ioctl",
            actual=f"MESSAGE(1)={has_msg_1}, MESSAGE(0)={has_msg_0}",
            check_type="constraint",
        )
    )

    # 8. close(fd) called on the exit path.
    has_close = has_api_call(stripped, "close")
    details.append(
        CheckDetail(
            check_name="close_called",
            passed=has_close,
            expected="close(fd) called",
            actual="present" if has_close else "missing",
            check_type="constraint",
        )
    )

    # 9. perror or fprintf(stderr, ...) on failure paths.
    has_perror = has_api_call(stripped, "perror") or bool(
        re.search(r"fprintf\s*\(\s*stderr", stripped)
    )
    details.append(
        CheckDetail(
            check_name="perror_on_failure",
            passed=has_perror,
            expected="perror() or fprintf(stderr, ...) used on ioctl failure",
            actual="present" if has_perror else "missing",
            check_type="constraint",
        )
    )

    # 10. No Arduino SPI.transfer / SPI.begin.
    has_arduino = bool(re.search(r"\bSPI\.\s*(transfer|begin)\s*\(", stripped))
    details.append(
        CheckDetail(
            check_name="no_arduino_spi_api",
            passed=not has_arduino,
            expected="No Arduino SPI.transfer() / SPI.begin()",
            actual="clean" if not has_arduino else "WRONG: Arduino API",
            check_type="constraint",
        )
    )

    # 11. Does NOT fall back to write()/read() on the fd for the transaction.
    # write/read on spidev fd is a legacy half-duplex shortcut; the ioctl
    # transaction is required for simultaneous TX+RX.
    # Match write(fd, ...) and read(fd, ...) patterns; the reference uses
    # close(fd) which must NOT match here.
    has_write_fd = bool(re.search(r"\bwrite\s*\(\s*fd\s*,", stripped))
    has_read_fd = bool(re.search(r"\bread\s*\(\s*fd\s*,", stripped))
    details.append(
        CheckDetail(
            check_name="no_write_read_fallback",
            passed=not (has_write_fd or has_read_fd),
            expected="No write(fd,...)/read(fd,...) on spidev — use ioctl transfer",
            actual=(
                f"write={has_write_fd}, read={has_read_fd}"
                if (has_write_fd or has_read_fd)
                else "clean"
            ),
            check_type="constraint",
        )
    )

    # 12. Speed set to 1_000_000 somewhere (either as direct value or macro
    # that resolves to it).
    has_speed_1m = bool(
        re.search(r"\b1000000\b|\b1_000_000\b|\b1000000u?\b|\b1000000U\b", stripped)
    )
    details.append(
        CheckDetail(
            check_name="speed_1mhz_configured",
            passed=has_speed_1m,
            expected="Speed = 1_000_000 (1 MHz) per prompt",
            actual="present" if has_speed_1m else "missing",
            check_type="constraint",
        )
    )

    # 13. No cross-platform APIs.
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace", "POSIX"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS / Zephyr / Arduino / STM32 HAL APIs",
            actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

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

    _add("every_ioctl_result_checked", _fl_all_checked(generated_code, "ioctl"),
         "every ioctl() result is tested")
    _add("ioctl_error_paths_close_fd", _fl_error_branches_release(generated_code, "ioctl", ("close",), ("open",)),
         "ioctl() failure paths close the fd before leaving")
    _add("ioctl_failure_exits_nonzero", _fl_error_status_nonzero(generated_code, "ioctl"),
         "an ioctl() failure ends in a non-zero exit status")

    return details
