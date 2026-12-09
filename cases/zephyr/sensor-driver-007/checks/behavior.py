"""Behavioral checks for sensor FIFO batch read."""

from embedeval.check_utils import eval_int_expr
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import extract_function_body, function_bodies, resolve_define
import re
from embedeval.check_utils import blank_comments, strip_string_literals


# --- safety rules (seeded-bug audit 2026-12, round 2): sample buffer size ---


def _sb_value(expr: str, defines: dict[str, str]) -> int | None:
    """Integer value of a constant size expression; None if it does not resolve."""
    for _ in range(8):
        new = re.sub(r"\b[A-Za-z_]\w*\b",
                     lambda m: f"({defines[m.group(0)]})" if m.group(0) in defines else m.group(0),
                     expr)
        if new == expr:
            break
        expr = new
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    expr = re.sub(r"0[xX][0-9a-fA-F]+", lambda m: str(int(m.group(0), 16)), expr)
    if not re.fullmatch(r"[\s\d()+*/-]+", expr) or not re.search(r"\d", expr):
        return None
    tokens = re.findall(r"\d+|[()+*/-]", expr)
    pos = 0

    def atom() -> int:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            val = add()
            pos += 1  # ')'
            return val
        if tok == "-":
            return -atom()
        return int(tok)

    def mul() -> int:
        nonlocal pos
        val = atom()
        while pos < len(tokens) and tokens[pos] in "*/":
            op = tokens[pos]
            pos += 1
            rhs = atom()
            val = val * rhs if op == "*" else val // rhs
        return val

    def add() -> int:
        nonlocal pos
        val = mul()
        while pos < len(tokens) and tokens[pos] in "+-":
            op = tokens[pos]
            pos += 1
            rhs = mul()
            val = val + rhs if op == "+" else val - rhs
        return val

    try:
        val = add()
    except (IndexError, ValueError, ZeroDivisionError):
        return None
    return val if pos == len(tokens) else None


def undersized_sample_buffers(code: str) -> list[str]:
    """struct sensor_sample arrays with fewer than FIFO_MAX_DEPTH entries.

    burst_read_fifo() accepts any count up to FIFO_MAX_DEPTH, so the buffer it
    fills must hold that many samples. Sizes are compared after #define
    resolution (``samples[FIFO_MAX_DEPTH / 2]`` is 16, ``samples[MAX_SAMPLES]``
    with ``#define MAX_SAMPLES FIFO_MAX_DEPTH`` is 32); sizes that do not
    resolve to a number are not judged.
    """
    b = strip_string_literals(blank_comments(code))
    defines = dict(
        re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?![\w(])[ \t]+(.+?)[ \t]*$", b, re.M)
    )
    depth = _sb_value("FIFO_MAX_DEPTH", defines)
    if depth is None:
        return []
    bad = []
    for m in re.finditer(r"\bstruct\s+sensor_sample\s+(\w+)\s*\[([^\]]*)\]", b):
        size = _sb_value(m.group(2), defines)
        if size is not None and size < depth:
            bad.append(f"{m.group(1)}[{m.group(2).strip()}] = {size} < {depth}")
    return bad

# --- failure-path helpers (hardening 2026-12-09) --------------------------
# A failure of an API call must leave the function with an error: either the
# call's result is tested and the failure branch returns non-zero / jumps to a
# cleanup label, or the result variable itself is returned. Accepts
# `ret = api(); if (ret < 0) {...return ret;}`, `if (ret) return -EIO;`,
# `if ((ret = api()) != 0) goto err;`, `return api();`,
# `if (ret == 0) {...} return ret;`, and "first error" accumulation
# (`if (ret < 0 && !err) err = ret; ... return err;`).
_ERR_EXIT = re.compile(r"\breturn\s+(?!0\s*;)(?!\(\s*0\s*\)\s*;)[^;]+;|\bgoto\s+\w+\s*;")


def _blank_noise(code: str) -> str:
    def _sp(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = re.sub(r"/\*.*?\*/", _sp, code, flags=re.DOTALL)
    code = re.sub(r"//[^\n]*", _sp, code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code)


def _match_close(text: str, i: int, op: str, cl: str) -> int:
    depth = 0
    for j in range(i, len(text)):
        if text[j] == op:
            depth += 1
        elif text[j] == cl:
            depth -= 1
            if depth == 0:
                return j
    return len(text)


def _stmt_at(text: str, i: int) -> tuple[str, int]:
    """The statement or {block} starting at/after i, and the index after it."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        end = _match_close(text, i, "{", "}")
        return text[i + 1 : end], end + 1
    m = re.match(r"\s*(if|while|for)\s*\(", text[i:])
    if m:
        pe = _match_close(text, i + m.end() - 1, "(", ")")
        body, end = _stmt_at(text, pe + 1)
        return text[i : pe + 1] + body, end
    end = text.find(";", i)
    end = len(text) if end == -1 else end + 1
    return text[i:end], end


def _if_branches(text: str, open_paren: int) -> tuple[str, str, str, int]:
    """(condition, then-branch, else-branch, end) of the `if (` at open_paren."""
    pe = _match_close(text, open_paren, "(", ")")
    cond = text[open_paren + 1 : pe]
    then, end = _stmt_at(text, pe + 1)
    els = ""
    m = re.match(r"\s*else\b", text[end:])
    if m:
        els, end = _stmt_at(text, end + m.end())
    return cond, then, els, end


_SUCCESS_TEST = re.compile(r"==\s*(?:0|HAL_OK)\b|>=\s*0\b|^\s*!\s*\(?\s*\w+\s*\(")


def _failure_branch(cond: str, then: str, els: str) -> str:
    if _SUCCESS_TEST.search(cond) and not re.search(r"!=|<\s*0|<=\s*0", cond):
        return els
    return then


def _branch_exits(
    branch: str, rest: str, exit_re: "re.Pattern[str]", var: str | None = None
) -> bool:
    if exit_re.search(branch):
        return True
    if var is None:
        return False
    for keep in re.finditer(rf"\b(\w+)\s*=\s*{re.escape(var)}\s*;", branch):
        if re.search(rf"\breturn\s+\(?\s*{re.escape(keep.group(1))}\s*\)?\s*;", rest):
            return True
    return False


def _site_exits(b: str, s: int, exit_re: "re.Pattern[str]") -> bool:
    before = b[:s]
    if re.search(r"\breturn\s*\(?\s*$", before):
        return True
    enclosing = None
    for m in re.finditer(r"\bif\s*\(", before):
        op = m.end() - 1
        if _match_close(b, op, "(", ")") > s:
            enclosing = op
    if enclosing is not None:
        cond, then, els, end = _if_branches(b, enclosing)
        return _branch_exits(_failure_branch(cond, then, els), b[s:], exit_re)
    m = re.search(r"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?$", before)
    if not m:
        return False
    var = m.group(1)
    stmt_end = b.find(";", s)
    rest = b[stmt_end + 1 :] if stmt_end != -1 else ""
    again = re.search(rf"\b{re.escape(var)}\s*=(?!=)", rest)
    if again:
        rest = rest[: again.start()]
    for im in re.finditer(r"\bif\s*\(", rest):
        cond, then, els, end = _if_branches(rest, im.end() - 1)
        if re.search(rf"\b{re.escape(var)}\b", cond) and _branch_exits(
            _failure_branch(cond, then, els), b[s:], exit_re, var
        ):
            return True
    return bool(re.search(rf"\breturn\s+\(?\s*{re.escape(var)}\s*\)?\s*;", rest))


def _reaching(code: str, apis: list[str], depth: int = 2) -> set[str]:
    """`apis` plus every function that (through helpers) calls one of them."""
    bodies = dict(function_bodies(_blank_noise(code)))
    names = set(apis)
    for _ in range(depth):
        for name, body in bodies.items():
            if name not in names and re.search(
                r"\b(?:%s)\s*\(" % "|".join(map(re.escape, sorted(names))), body
            ):
                names.add(name)
    return names


def failure_exits(body: str, apis: set[str] | list[str], exit_re: "re.Pattern[str]" = _ERR_EXIT) -> bool | None:
    """True when every call of `apis` in `body` leaves on failure; None if none called."""
    b = _blank_noise(body)
    pat = re.compile(r"\b(?:%s)\s*\(" % "|".join(map(re.escape, sorted(apis))))
    sites = [m.start() for m in pat.finditer(b)]
    if not sites:
        return None
    return all(_site_exits(b, s, exit_re) for s in sites)
# --------------------------------------------------------------------------


def _eval_bound(code: str, expr: str) -> int | None:
    """Value of a bound like `FIFO_MAX_DEPTH`, `FIFO_MAX_DEPTH + 1`, `32`, `(32U)`."""
    expr = re.sub(r"\(\s*(?:int|int32_t|uint32_t|size_t|unsigned)\s*\)", "", expr)
    expr = re.sub(r"\b(\d+)[uUlL]+\b", r"\1", expr)
    for _ in range(3):
        expr = re.sub(
            r"\b([A-Z_][A-Z0-9_]*)\b",
            lambda m: str(resolve_define(code, m.group(1)) if resolve_define(code, m.group(1)) is not None else m.group(1)),
            expr,
        )
    if not re.fullmatch(r"[\d\s+\-*()]+", expr):
        return None
    try:
        return eval_int_expr(expr)
    except Exception:
        return None


def _if_conditions(text: str) -> list[str]:
    conds = []
    for m in re.finditer(r"\b(?:if|while)\s*\(", text):
        op = m.end() - 1
        conds.append(text[op + 1 : _match_close(text, op, "(", ")")])
    return conds


def _count_guards(code: str) -> tuple[bool, bool]:
    """(upper bound rejects > FIFO_MAX_DEPTH, lower bound rejects <= 0) for some guarded variable."""
    b = _blank_noise(code)
    depth = resolve_define(code, "FIFO_MAX_DEPTH") or 32
    upper_vars: set[str] = set()
    operand = r"([\w\s+\-*()]+?)"
    for cond in _if_conditions(b):
        for part in re.split(r"&&|\|\|", cond):
            part = part.strip().strip("()").strip()
            for var, op, rhs in re.findall(rf"\b([a-z_]\w*)\s*(>=|>|<=|<)\s*{operand}\s*$", part):
                if "FIFO_MAX_DEPTH" not in rhs and not re.fullmatch(r"\s*\d+[uU]?\s*", rhs):
                    continue
                val = _eval_bound(code, rhs)
                if val is None or ("FIFO_MAX_DEPTH" not in rhs and val < depth // 2):
                    continue  # a small literal is the lower bound, not this one
                if (op == ">" and val <= depth) or (op == ">=" and val <= depth + 1) or (
                    op == "<=" and val <= depth) or (op == "<" and val <= depth + 1):
                    upper_vars.add(var)
            for lhs, op, var in re.findall(rf"^{operand}\s*(<|<=)\s*([a-z_]\w*)\b", part):
                val = _eval_bound(code, lhs) if "FIFO_MAX_DEPTH" in lhs else None
                if val is not None and ((op == "<" and val <= depth) or (op == "<=" and val <= depth + 1)):
                    upper_vars.add(var)
    lower = False
    for var in upper_vars:
        v = re.escape(var)
        for cond in _if_conditions(b):
            if re.search(rf"\b{v}\s*(<=\s*0|<\s*1|>\s*0|>=\s*1)\b|\b0\s*(>=|<)\s*{v}\b|\b1\s*(>|<=)\s*{v}\b", cond) or (
                re.search(rf"\b{v}\s*<\s*0\b", cond) and re.search(rf"\b{v}\s*==\s*0\b|!\s*{v}\b", cond)
            ):
                lower = True
    return bool(upper_vars), lower


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate sensor FIFO batch read behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Watermark checked BEFORE burst read
    # (LLM failure: reading a fixed number of samples without checking watermark)
    watermark_pos = find_in_code(generated_code, "watermark")
    if watermark_pos == -1:
        watermark_pos = generated_code.lower().find("watermark")
    burst_pos = find_in_code(generated_code, "burst_read")
    if burst_pos == -1:
        burst_pos = find_in_code(generated_code, "sensor_sample_fetch")
    details.append(
        CheckDetail(
            check_name="watermark_before_burst_read",
            passed=watermark_pos != -1 and burst_pos != -1 and watermark_pos < burst_pos,
            expected="Watermark read BEFORE burst/batch read loop",
            actual="correct" if (watermark_pos != -1 and burst_pos != -1 and watermark_pos < burst_pos)
                   else "missing watermark check or read without checking watermark first",
            check_type="constraint",
        )
    )

    # Check 2: Buffer declared with FIFO_MAX_DEPTH capacity (not undersized)
    # (LLM failure: declaring buffer smaller than FIFO depth, e.g., samples[8] for 32-deep FIFO)
    has_fifo_max_in_buffer = (
        scoped_contains(generated_code, 'FIFO_MAX_DEPTH', scope='code_only')
        and scoped_contains(generated_code, 'sensor_sample', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="buffer_sized_for_max_fifo",
            passed=has_fifo_max_in_buffer,
            expected="Sample buffer declared with FIFO_MAX_DEPTH capacity",
            actual="correct" if has_fifo_max_in_buffer
                   else "missing — buffer may be too small for full FIFO depth",
            check_type="constraint",
        )
    )

    # Check 2b: the relation, not just the name: every sample array must hold
    # FIFO_MAX_DEPTH entries (FIFO_MAX_DEPTH / 2 mentions the name and is half).
    small_bufs = undersized_sample_buffers(generated_code)
    details.append(
        CheckDetail(
            check_name="sample_buffer_holds_fifo_max_depth",
            passed=not small_bufs,
            expected="struct sensor_sample buffer has at least FIFO_MAX_DEPTH entries",
            actual="ok" if not small_bufs else f"undersized: {small_bufs}",
            check_type="constraint",
        )
    )

    # Check 3: Burst read count matches watermark count (not fixed)
    # (LLM failure: always reading FIFO_MAX_DEPTH samples regardless of watermark)
    has_dynamic_count = (
        scoped_contains(generated_code, 'count', scope='code_only')
        and scoped_contains(generated_code, 'sensor_sample_fetch', scope='code_only')
        and "watermark" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="burst_count_from_watermark",
            passed=has_dynamic_count,
            expected="Burst read count driven by watermark value, not hardcoded",
            actual="correct" if has_dynamic_count
                   else "missing — reading fixed count, ignoring actual FIFO fill level",
            check_type="constraint",
        )
    )

    # Check 4: Buffer overflow guard (count > FIFO_MAX_DEPTH rejected)
    # (LLM failure: no guard, reading past buffer end if FIFO reports > max)
    has_overflow_guard = (
        (scoped_contains(generated_code, 'count > ', scope='code_only') or scoped_contains(generated_code, 'count >= ', scope='code_only'))
        and scoped_contains(generated_code, 'FIFO_MAX_DEPTH', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="overflow_guard_active",
            passed=has_overflow_guard,
            expected="Guard: count > FIFO_MAX_DEPTH rejected with error return",
            actual="present" if has_overflow_guard
                   else "missing — burst read can overflow the sample buffer!",
            check_type="constraint",
        )
    )

    # Check 5: device_is_ready checked before use
    has_device_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_device_ready,
            expected="device_is_ready() checked before using sensor",
            actual="present" if has_device_ready else "missing (no device readiness check)",
            check_type="constraint",
        )
    )

    # Check: errors propagate ("Return 0 on success, propagate error on
    # failure"; "On any error: print error index and return error").
    # read_fifo_watermark and burst_read_fifo are named by the prompt; their
    # sensor calls may go through helpers.
    blanked = _blank_noise(generated_code)
    wm_body = extract_function_body(blanked, "read_fifo_watermark")
    wm_ok = failure_exits(wm_body, _reaching(generated_code, ["sensor_attr_get"]) - {"read_fifo_watermark"}) if wm_body else None
    details.append(
        CheckDetail(
            check_name="watermark_error_propagated",
            passed=wm_ok is True,
            expected="read_fifo_watermark returns the error when sensor_attr_get fails",
            actual="propagated" if wm_ok
                   else ("read_fifo_watermark/sensor_attr_get not found" if wm_ok is None
                         else "attr_get failure swallowed (count left unset, success returned)"),
            check_type="constraint",
        )
    )
    br_body = extract_function_body(blanked, "burst_read_fifo")
    br_ok = failure_exits(
        br_body,
        _reaching(generated_code, ["sensor_sample_fetch", "sensor_channel_get"]) - {"burst_read_fifo"},
    ) if br_body else None
    details.append(
        CheckDetail(
            check_name="burst_read_errors_propagated",
            passed=br_ok is True,
            expected="every sensor_sample_fetch/sensor_channel_get failure in burst_read_fifo returns the error",
            actual="propagated" if br_ok
                   else ("burst_read_fifo/sensor reads not found" if br_ok is None
                         else "a fetch/channel_get failure is ignored (garbage sample kept)"),
            check_type="constraint",
        )
    )

    # Check: count bounds — the guard must reject count > FIFO_MAX_DEPTH (not
    # FIFO_MAX_DEPTH + 1) and count <= 0, with #define'd bounds resolved.
    upper_ok, lower_ok = _count_guards(generated_code)
    details.append(
        CheckDetail(
            check_name="count_guard_exact_bounds",
            passed=upper_ok and lower_ok,
            expected="count rejected when count <= 0 or count > FIFO_MAX_DEPTH",
            actual="correct" if upper_ok and lower_ok
                   else ("upper bound admits more than FIFO_MAX_DEPTH samples" if not upper_ok
                         else "no count <= 0 guard"),
            check_type="constraint",
        )
    )

    # Check: the burst length passed to burst_read_fifo comes from a variable
    # (the watermark), not a fixed number or macro.
    fixed_args = []
    for m in re.finditer(r"\bburst_read_fifo\s*\(", blanked):
        before = blanked[: m.start()].rstrip()
        if re.search(r"\b(?:static\s+)?int\s*$", before):
            continue  # definition / prototype
        args = blanked[m.end() : _match_close(blanked, m.end() - 1, "(", ")")]
        parts = [a.strip() for a in re.split(r",(?![^()]*\))", args)]
        if len(parts) >= 3 and not re.search(r"\b[a-z_]\w*\b", re.sub(r"\b\d+[uUlL]*\b", "", parts[2])):
            fixed_args.append(parts[2])
    details.append(
        CheckDetail(
            check_name="burst_length_from_watermark",
            passed=not fixed_args,
            expected="burst_read_fifo called with the watermark count, not a fixed number",
            actual="count from a variable" if not fixed_args
                   else f"fixed burst length passed: {fixed_args}",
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
