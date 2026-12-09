"""Behavioral checks for RAM budget constraint on 32KB target."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments


# --- safety rules (seeded-bug audit 2026-12, round 2): array bounds ---
#
# A constant-bound for loop that indexes a fixed-size array past its end
# (``for (w = 0; w <= FILTER_WINDOW; w++) state[ch * FILTER_WINDOW + w]``)
# writes into the next buffer; native_sim does not trap it. The check only
# judges what it can evaluate exactly: arrays whose dimensions resolve to
# numbers, and subscripts built from constants and the counters of enclosing
# `for` loops with constant bounds, combined with + and * only (so the largest
# value is reached at every counter's maximum). Anything else (ring indices,
# `%`, subtraction, counters changed in the body) is not judged.

_OOB_KEYWORDS = {"return", "case", "goto", "else", "do", "sizeof", "typedef"}


def _oob_blank(code: str) -> str:
    def _b(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = blank_comments(code)
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', _b, code)
    return re.sub(r"'(?:[^'\\\n]|\\.)+'", _b, code)


def _oob_close(code: str, open_idx: int) -> int:
    opener = code[open_idx]
    closer = {"(": ")", "[": "]", "{": "}"}[opener]
    depth = 0
    for i in range(open_idx, len(code)):
        if code[i] == opener:
            depth += 1
        elif code[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _oob_value(expr: str, defines: dict[str, str], subst: dict[str, int] | None = None) -> int | None:
    """Value of a +/* expression of non-negative constants; None otherwise."""
    subst = subst or {}
    for _ in range(8):
        new = re.sub(
            r"\b[A-Za-z_]\w*\b",
            lambda m: (
                f"({subst[m.group(0)]})" if m.group(0) in subst
                else f"({defines[m.group(0)]})" if m.group(0) in defines
                else m.group(0)
            ),
            expr,
        )
        if new == expr:
            break
        expr = new
    expr = re.sub(r"\(\s*(?:const\s+)?(?:unsigned\s+)?(?:u?int(?:8|16|32|64)?_t|size_t|int|unsigned|long)\s*\)", " ", expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    expr = re.sub(r"0[xX][0-9a-fA-F]+", lambda m: str(int(m.group(0), 16)), expr)
    if not re.fullmatch(r"[\s\d()+*]+", expr) or not re.search(r"\d", expr):
        return None
    tokens = re.findall(r"\d+|[()+*]", expr)
    pos = 0

    def atom() -> int:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            val = add()
            if tokens[pos] != ")":
                raise ValueError
            pos += 1
            return val
        if not tok.isdigit():
            raise ValueError
        return int(tok)

    def mul() -> int:
        nonlocal pos
        val = atom()
        while pos < len(tokens) and tokens[pos] == "*":
            pos += 1
            val *= atom()
        return val

    def add() -> int:
        nonlocal pos
        val = mul()
        while pos < len(tokens) and tokens[pos] == "+":
            pos += 1
            val += mul()
        return val

    try:
        val = add()
    except (IndexError, ValueError):
        return None
    return val if pos == len(tokens) else None


def out_of_bounds_subscripts(code: str) -> list[str]:
    """Subscripts that provably reach past the end of a fixed-size array."""
    b = _oob_blank(code)
    defines = dict(
        re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?![\w(])[ \t]+(.+?)[ \t]*$", b, re.M)
    )
    b = re.sub(r"^[ \t]*#(?:[^\n]*\\\n)*[^\n]*", lambda m: re.sub(r"[^\n]", " ", m.group(0)), b, flags=re.M)

    # Array declarations: name -> dimensions; declaration spans are skipped
    dims: dict[str, list[int | None]] = {}
    conflict: set[str] = set()
    decl_spans: list[tuple[int, int]] = []
    decl_re = re.compile(
        r"^\s*(?:(?:static|const|volatile|register|extern)\s+)*"
        r"(?:(?:struct|enum|union|unsigned|signed)\s+)?(\w+)[\s*]+(?:(?:const|volatile)\s+)*"
        r"(\w+)\s*((?:\[[^\]]*\]\s*)+)"
    )
    for piece in re.finditer(r"[^;{}]+", b):
        m = decl_re.match(piece.group(0))
        if not m or m.group(1) in _OOB_KEYWORDS:
            continue
        name = m.group(2)
        sizes = [_oob_value(d, defines) for d in re.findall(r"\[([^\]]*)\]", m.group(3))]
        if name in dims and dims[name] != sizes:
            conflict.add(name)
        dims[name] = sizes
        decl_spans.append((piece.start() + m.start(2), piece.start() + m.end(3)))

    # Counted for loops: (body start, body end, var, max value)
    loops: list[tuple[int, int, str, int]] = []
    for m in re.finditer(r"\bfor\s*\(", b):
        hdr_end = _oob_close(b, m.end() - 1)
        parts = b[m.end() : hdr_end].split(";")
        if len(parts) != 3:
            continue
        init, cond, incr = (p.strip() for p in parts)
        im = re.fullmatch(r"(?:[\w\s*]+\s)?(\w+)\s*=\s*(.+)", init, re.S)
        if not im:
            continue
        var = im.group(1)
        low = _oob_value(im.group(2), defines)
        if low is None:
            continue
        if not re.fullmatch(
            rf"(?:\+\+\s*{var}|{var}\s*\+\+|{var}\s*\+=\s*1[uU]?|{var}\s*=\s*{var}\s*\+\s*1[uU]?)", incr
        ):
            continue
        cm = re.fullmatch(rf"{var}\s*(<=?)\s*(.+)", cond, re.S) or re.fullmatch(
            rf"(.+?)\s*(>=?)\s*{var}", cond, re.S
        )
        if not cm:
            continue
        if cm.group(1) in ("<", "<="):
            op, bound = cm.group(1), cm.group(2)
        else:
            op, bound = {">": "<", ">=": "<="}[cm.group(2)], cm.group(1)
        hi = _oob_value(bound, defines)
        if hi is None:
            continue
        top = hi if op == "<=" else hi - 1
        if top < low:
            continue
        after = hdr_end + 1
        brace = re.match(r"\s*\{", b[after:])
        if brace:
            start = after + brace.end() - 1
            end = _oob_close(b, start)
        else:
            start, end = after, b.find(";", after)
        body = b[start:end]
        if re.search(rf"(?:\b{var}\s*(?:[-+*/%&|^]?=(?!=)|\+\+|--))|(?:(?:\+\+|--)\s*{var}\b)", body):
            continue  # counter changed inside the body
        # A counter tested inside the body (if/while condition, ternary, break)
        # may guard the access; such loops are not judged.
        guarded = bool(re.search(r"\?|\bbreak\b", body)) or any(
            re.search(rf"\b{var}\b", body[c.end() : _oob_close(body, c.end() - 1)])
            for c in re.finditer(r"\b(?:if|while)\s*\(", body)
        )
        if not guarded:
            loops.append((start, end, var, top))

    bad: list[str] = []
    for name, sizes in dims.items():
        if name in conflict:
            continue
        for m in re.finditer(rf"\b{re.escape(name)}\s*\[", b):
            if any(s <= m.start() < e for s, e in decl_spans):
                continue
            if re.search(r"&\s*(?:\w+\s*(?:\.|->)\s*)*$", b[: m.start()]):
                continue  # &arr[n]: one-past-the-end addresses are legal
            subst: dict[str, int] = {}
            for start, end, var, top in sorted(loops, key=lambda lp: lp[0]):
                if start < m.start() < end:
                    subst[var] = top  # inner loops are later and override
            if not subst:
                continue  # only loop-driven subscripts are judged
            pos = m.end() - 1
            for dim in sizes:
                if pos >= len(b) or b[pos] != "[":
                    break
                close = _oob_close(b, pos)
                index = b[pos + 1 : close]
                if dim is not None and any(re.search(rf"\b{v}\b", index) for v in subst):
                    value = _oob_value(index, defines, subst)
                    if value is not None and value >= dim:
                        bad.append(f"{name}[{index.strip()}] reaches {value}, size {dim}")
                nxt = re.match(r"\s*\[", b[close + 1 :])
                if not nxt:
                    break
                pos = close + 1 + nxt.end() - 1
    return bad

# Map C type names to byte widths for accurate RAM estimation
_TYPE_WIDTHS = {
    "uint8_t": 1, "int8_t": 1, "char": 1,
    "uint16_t": 2, "int16_t": 2,
    "uint32_t": 4, "int32_t": 4, "float": 4, "int": 4,
    "double": 8,
}

_TYPE_PATTERN = (
    r"(uint8_t|uint16_t|uint32_t|int8_t|int16_t|int32_t"
    r"|char|int|float|double)"
)


def _resolve_size_expr(expr: str, define_vals: dict[str, int]) -> int:
    """Resolve a size expression like '16', 'BUF_SIZE', or 'A * B'."""
    expr = expr.strip()
    # Pure integer
    try:
        return int(expr)
    except ValueError:
        pass
    # Single define
    if expr in define_vals:
        return define_vals[expr]
    # Product of two defines: A * B
    parts = re.split(r"\s*\*\s*", expr)
    if len(parts) == 2:
        a = define_vals.get(parts[0].strip(), 0)
        b = define_vals.get(parts[1].strip(), 0)
        if a and b:
            return a * b
    return 0


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate RAM-constrained buffer sizing."""
    details: list[CheckDetail] = []

    # Collect #define values
    define_vals: dict[str, int] = {}
    for m in re.finditer(r"#define\s+(\w+)\s+(\d+)", generated_code):
        define_vals[m.group(1)] = int(m.group(2))

    # Find all static array declarations with byte-accurate sizes
    array_bytes: list[int] = []
    for m in re.finditer(
        _TYPE_PATTERN + r"\s+\w+\s*\[\s*([^]]+)\s*\]",
        generated_code,
    ):
        type_name = m.group(1)
        size_expr = m.group(2)
        elem_bytes = _TYPE_WIDTHS.get(type_name, 1)
        elem_count = _resolve_size_expr(size_expr, define_vals)
        if elem_count > 0:
            array_bytes.append(elem_count * elem_bytes)

    # Check 1: No single buffer exceeds 4KB
    max_buf = max(array_bytes) if array_bytes else 0
    details.append(
        CheckDetail(
            check_name="no_oversized_buffer",
            passed=max_buf <= 4096,
            expected="No single buffer > 4096 bytes "
            "(4KB limit for 32KB RAM target)",
            actual=f"largest buffer: {max_buf} bytes"
            if array_bytes else "no static arrays found",
            check_type="constraint",
        )
    )

    # Check 2: Total static allocation reasonable (< 8KB)
    total = sum(array_bytes)
    details.append(
        CheckDetail(
            check_name="total_static_allocation_bounded",
            passed=total <= 8192,
            expected="Total static buffer allocation < 8KB",
            actual=f"total: {total} bytes",
            check_type="constraint",
        )
    )

    # Check 3: Uses #define for buffer sizes, not magic numbers
    raw_numeric = len(re.findall(
        _TYPE_PATTERN + r"\s+\w+\s*\[\s*\d{3,}\s*\]",
        generated_code,
    ))
    details.append(
        CheckDetail(
            check_name="no_magic_buffer_sizes",
            passed=raw_numeric == 0,
            expected="Buffer sizes use #define constants, not magic numbers",
            actual="clean" if raw_numeric == 0
            else f"{raw_numeric} buffers with hardcoded numeric sizes (>99)",
            check_type="constraint",
        )
    )

    # Check 4: Uses printk (not printf — embedded target)
    has_printk = scoped_contains(generated_code, 'printk(', scope='code_only')
    has_only_printf = scoped_contains(generated_code, 'printf(', scope='code_only') and "printk(" not in generated_code
    details.append(
        CheckDetail(
            check_name="uses_printk_not_printf",
            passed=has_printk and not has_only_printf,
            expected="Uses printk (Zephyr), not printf (POSIX)",
            actual="printk used" if has_printk else "printf used or no output",
            check_type="constraint",
        )
    )

    # Safety rule: the pipeline's static buffers are written in counted loops;
    # a loop bound past an array's size (w <= FILTER_WINDOW) writes into the
    # neighbouring buffer. Only provable overruns fail (see helper).
    oob = out_of_bounds_subscripts(generated_code)
    details.append(
        CheckDetail(
            check_name="loop_indices_within_array_bounds",
            passed=not oob,
            expected="no counted loop indexes a static buffer past its declared size",
            actual="ok" if not oob else f"out of bounds: {oob}",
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
