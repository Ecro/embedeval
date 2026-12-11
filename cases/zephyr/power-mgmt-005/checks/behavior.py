"""Behavioral checks for multi-device PM ordering with rollback."""

import ast
import operator
import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import extract_function_body, function_bodies
from embedeval.check_utils import _call_sites, _enclosing_function


_CAST = re.compile(
    r"\(\s*(?:const\s+)?(?:unsigned\s+|signed\s+)?"
    r"(?:int|long|short|char|size_t|ssize_t|u?int(?:8|16|32|64)_t)\s*\)"
)
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.floordiv,
    ast.FloorDiv: operator.floordiv,
}


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code
    )


def _safe_arith(expr: str) -> int | None:
    """Evaluate an integer expression of literals and + - * / only."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def walk(node: ast.AST) -> int | None:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            val = walk(node.operand)
            return None if val is None else -val
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = walk(node.left), walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, (ast.Div, ast.FloorDiv)) and right == 0:
                return None
            return _BIN_OPS[type(node.op)](left, right)
        return None

    return walk(tree)


def _initializer_entries(code: str, name: str) -> int | None:
    """Number of top-level entries in the brace initializer of array ``name``."""
    match = re.search(rf"\b{re.escape(name)}\s*\[[^\]]*\]\s*=\s*\{{", code)
    if not match:
        return None
    depth, items, current = 1, 0, ""
    for ch in code[match.end() :]:
        if ch in "{(":
            depth += 1
        elif ch in "})":
            depth -= 1
            if depth == 0:
                break
        if ch == "," and depth == 1:
            items += bool(current.strip())
            current = ""
        else:
            current += ch
    return items + bool(current.strip())


def _enum_values(code: str) -> dict[str, int]:
    """Map every enumerator to its value (implicit values counted up)."""
    values: dict[str, int] = {}
    for body in re.findall(r"\benum\b\s*\w*\s*\{([^}]*)\}", code):
        nxt = 0
        for item in body.split(","):
            item = item.strip()
            if not item:
                continue
            name, _, rhs = item.partition("=")
            name = name.strip()
            if rhs.strip():
                val = _int_value(code, rhs, 0, values)
                if val is None:
                    break
                nxt = val
            values[name] = nxt
            nxt += 1
    return values


def _int_value(
    code: str, expr: str, depth: int = 0, enums: dict[str, int] | None = None
) -> int | None:
    """Integer value of a C expression: literals, #defines, enums, ARRAY_SIZE."""
    if depth > 5:
        return None
    if enums is None:
        enums = _enum_values(code)
    expr = _CAST.sub(" ", expr)

    def array_size(m: "re.Match[str]") -> str:
        n = _initializer_entries(code, m.group(1))
        return str(n) if n is not None else "_unresolved_"

    expr = re.sub(r"\bARRAY_SIZE\s*\(\s*(\w+)\s*\)", array_size, expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\b", lambda m: str(int(m.group(1), 0)), expr)

    def ident(m: "re.Match[str]") -> str:
        name = m.group(0)
        if name in enums:
            return str(enums[name])
        define = re.search(rf"^\s*#\s*define\s+{name}\s+(.+)$", code, re.MULTILINE)
        if define:
            val = _int_value(code, define.group(1), depth + 1, enums)
            if val is not None:
                return str(val)
        return "_unresolved_"

    expr = re.sub(r"\b[A-Za-z_]\w*\b", ident, expr)
    if "_unresolved_" in expr:
        return None
    return _safe_arith(expr)


def _function_window(blanked: str, pos: int) -> int:
    """Start of the top-level function holding ``pos`` (just past the
    previous column-0 closing brace)."""
    return blanked.rfind("\n}", 0, pos) + 1


def _entries_near(blanked: str, pos: int, name: str) -> int | None:
    """Entry count of array ``name``: its declaration in the function holding
    ``pos`` if there is one there, else the first one in the file."""
    lo = _function_window(blanked, pos)
    decl_re = rf"\b{re.escape(name)}\s*\[[^\]]*\]\s*=\s*\{{"
    decls = list(re.finditer(decl_re, blanked[lo:pos]))
    if decls:
        return _initializer_entries(blanked[lo + decls[-1].start():], name)
    return _initializer_entries(blanked, name)


def _loop_int(blanked: str, pos: int, expr: str) -> int | None:
    """``_int_value`` of a loop bound, also resolving a ``const`` local of the
    same function (``const size_t n = ARRAY_SIZE(order);``)."""
    val = _int_value(blanked, expr)
    if val is not None or not re.fullmatch(r"\s*\w+\s*", expr):
        return val
    lo = _function_window(blanked, pos)
    const_re = rf"\bconst\s+[\w\s]*?\b{re.escape(expr.strip())}\s*=\s*([^;]+);"
    decls = list(re.finditer(const_re, blanked[lo:pos]))
    if not decls:
        return None
    rhs = decls[-1].group(1)
    at = lo + decls[-1].start()

    def array_size(m: "re.Match[str]") -> str:
        n = _entries_near(blanked, at, m.group(1))
        return str(n) if n is not None else "_unresolved_"

    rhs = re.sub(r"\bARRAY_SIZE\s*\(\s*(\w+)\s*\)", array_size, rhs)
    return None if "_unresolved_" in rhs else _int_value(blanked, rhs)


def _suspend_loop_trips(blanked: str, site: int) -> int | None:
    """Trip count of the innermost for-loop around ``site`` (None if unknown).

    ``blanked`` is the source with comments and strings blanked.

    When the call indexes an array (``devs[i]``, ``tbl[i].dev``), the trip
    count is capped at that array's entry count.
    """
    best: tuple[int, int, str] | None = None
    for match in re.finditer(r"\bfor\s*\(", blanked):
        pos, depth = match.end(), 1
        while pos < len(blanked) and depth:
            depth += {"(": 1, ")": -1}.get(blanked[pos], 0)
            pos += 1
        header = blanked[match.end() : pos - 1]
        rest = pos
        while rest < len(blanked) and blanked[rest].isspace():
            rest += 1
        if rest < len(blanked) and blanked[rest] == "{":
            depth, end = 0, len(blanked)
            for i in range(rest, len(blanked)):
                depth += {"{": 1, "}": -1}.get(blanked[i], 0)
                if depth == 0:
                    end = i
                    break
        else:
            end = blanked.find(";", rest)
        if rest <= site <= end and (best is None or rest > best[0]):
            best = (rest, end, header)
    if best is None:
        return None
    parts = best[2].split(";")
    if len(parts) != 3:
        return None
    init = re.search(r"(\w+)\s*=\s*(.+)$", parts[0].strip(), re.DOTALL)
    if not init:
        return None
    var = init.group(1)
    # `for (i = N; i-- > 0;)`: the post-decrement in the condition runs the
    # body for i = N-1 .. 0, i.e. N times.
    post_dec = re.fullmatch(rf"\s*{var}\s*--\s*(?:>\s*0|!=\s*0)?\s*", parts[1])
    cond = re.fullmatch(
        rf"\s*{var}\s*(<=|<|>=|>|!=)\s*(.+?)\s*", parts[1], re.DOTALL
    )
    if post_dec and not parts[2].strip():
        start = _loop_int(blanked, best[0], init.group(2))
        return None if start is None else _cap_by_table(blanked, site, max(start, 0))
    if not cond:
        return None
    start = _loop_int(blanked, best[0], init.group(2))
    bound = _loop_int(blanked, best[0], cond.group(2))
    if start is None or bound is None:
        return None
    step = parts[2]
    if re.search(rf"{var}\s*\+\+|\+\+\s*{var}|{var}\s*\+=\s*1\b", step):
        span = {"<": bound - start, "!=": bound - start, "<=": bound - start + 1}
    elif re.search(rf"{var}\s*--|--\s*{var}|{var}\s*-=\s*1\b", step):
        span = {">": start - bound, "!=": start - bound, ">=": start - bound + 1}
    else:
        return None
    trips = span.get(cond.group(1))
    if trips is None:
        return None
    return _cap_by_table(blanked, site, max(trips, 0))


def _cap_by_table(blanked: str, site: int, trips: int) -> int:
    """Cap ``trips`` at the entry count of the array the call indexes."""
    call_end = blanked.find(";", site)
    indexed = re.search(r"\b(\w+)\s*\[", blanked[site:call_end])
    if indexed:
        entries = _entries_near(blanked, site, indexed.group(1))
        if entries is not None:
            trips = min(trips, entries)
    return trips


# --- dependency-order, rollback and state checks (resolve device sequences) ---
#
# Each check resolves which device every pm_device_action_run() call acts on:
# three explicit calls, a loop over a device table (ascending or descending,
# directly or through an order table / index enum / lookup helper), and a
# rollback loop nested in the error branch. Anything it cannot resolve passes:
# only a sequence it can work out is held to the required order.

_DEV_LETTER = re.compile(r"(?i)(?:dev|idx|device)_?([abc])\b")
_ERR_NAME = re.compile(r"\b(?:ret|rc|err|error|status|res|result|rret|r|rc2|ret2)\b")
_ACTIVE_W = re.compile(r"activ|resum|awake|running|powered", re.IGNORECASE)
_SUSP_W = re.compile(r"suspend|sleep|_off\b", re.IGNORECASE)


def _match_close(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket matching ``text[pos]``."""
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _block_span(text: str, pos: int) -> tuple[int, int]:
    """(start, end) of the statement or {block} at ``pos``."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        return pos, _match_close(text, pos, "{", "}")
    end = text.find(";", pos)
    return pos, len(text) if end == -1 else end + 1


def _ifs(text: str):
    """(cond, cond_start, then_start, then_end, else_start, else_end) per if."""
    for m in re.finditer(r"\bif\s*\(", text):
        close = _match_close(text, m.end() - 1, "(", ")")
        t0, t1 = _block_span(text, close)
        rest = re.match(r"\s*else\b", text[t1:])
        e0 = e1 = -1
        if rest:
            e0, e1 = _block_span(text, t1 + rest.end())
        yield text[m.end() : close - 1], m.start(), t0, t1, e0, e1


def _fors(text: str):
    """(header, body_start, body_end) per for-loop."""
    for m in re.finditer(r"\bfor\s*\(", text):
        close = _match_close(text, m.end() - 1, "(", ")")
        b0, b1 = _block_span(text, close)
        yield text[m.end() : close - 1], b0, b1


def _is_err_cond(cond: str) -> bool:
    return bool(_ERR_NAME.search(cond) or "pm_device_action_run" in cond)


def _err_regions(text: str) -> list[tuple[int, int]]:
    return [(t0, t1) for cond, _c, t0, t1, _e0, _e1 in _ifs(text) if _is_err_cond(cond)]


def _top_level_text(block: str) -> str:
    inner = block[1:-1] if block.startswith("{") else block
    while True:
        m = re.search(r"\{[^{}]*\}", inner)
        if not m:
            return inner
        inner = inner[: m.start()] + inner[m.end() :]


def _subst(expr: str, env: dict[str, str]) -> str:
    for _ in range(3):
        for var, val in env.items():
            expr = re.sub(rf"\b{re.escape(var)}\b", f"({val})", expr)
    return expr


def _array_entry(code: str, name: str, index: int) -> str | None:
    m = re.search(rf"\b{re.escape(name)}\s*\[[^\]]*\]\s*=\s*\{{", code)
    if not m:
        return None
    start = m.end() - 1
    body = code[start + 1 : _match_close(code, start, "{", "}") - 1]
    entries, depth, cur = [], 0, ""
    for ch in body + ",":
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
        if ch == "," and depth == 0:
            if cur.strip():
                entries.append(cur.strip())
            cur = ""
        else:
            cur += ch
    designated: dict[int, str] = {}
    plain: list[str] = []
    for e in entries:
        d = re.match(r"\[\s*([^\]]+)\]\s*=\s*(.+)$", e, re.DOTALL)
        if d:
            k = _int_value(code, d.group(1))
            if k is None:
                return None
            designated[k] = d.group(2)
        else:
            plain.append(e)
    if designated:
        return designated.get(index)
    return plain[index] if 0 <= index < len(plain) else None


def _split_subscript(expr: str) -> tuple[str, str, str] | None:
    """``NAME[INNER]rest`` -> (NAME, INNER, rest), else None."""
    m = re.match(r"\s*[&*]?\s*(\w+)\s*\[", expr)
    if not m:
        return None
    close = _match_close(expr, m.end() - 1, "[", "]")
    return m.group(1), expr[m.end() : close - 1], expr[close:]


def _int_of(expr: str, code: str, depth: int = 0) -> int | None:
    if depth > 4:
        return None
    expr = re.sub(r"\(\s*(?:const\s+)?(?:enum\s+\w+|int|unsigned|size_t)\s*\)", " ", expr).strip()
    while expr.startswith("(") and _match_close(expr, 0, "(", ")") == len(expr):
        expr = expr[1:-1].strip()
    sub = _split_subscript(expr)
    if sub and not sub[2].strip():
        idx = _int_of(sub[1], code, depth + 1)
        if idx is None:
            return None
        entry = _array_entry(code, sub[0], idx)
        return None if entry is None else _int_of(entry, code, depth + 1)
    return _int_value(code, expr)


def _letter_for_int(code: str, value: int) -> str | None:
    letters = {
        _DEV_LETTER.search(name).group(1).lower()
        for name, val in _enum_values(code).items()
        if val == value and _DEV_LETTER.search(name)
    }
    return letters.pop() if len(letters) == 1 else None


def _dev_letter(expr: str, code: str, bodies: dict[str, str], depth: int = 0) -> str | None:
    """Which of dev_a/dev_b/dev_c ``expr`` denotes (None if unresolved)."""
    if depth > 4:
        return None
    expr = expr.strip()
    sub = _split_subscript(expr)
    if sub:
        idx = _int_of(sub[1], code)
        if idx is None:
            return None
        entry = _array_entry(code, sub[0], idx)
        if entry is None:
            return None
        return _dev_letter(entry, code, bodies, depth + 1)
    call = re.match(r"\s*(\w+)\s*\((.*)\)\s*$", expr, re.DOTALL)
    if call and call.group(1) in bodies:
        idx = _int_of(call.group(2), code)
        if idx is not None:
            return _letter_for_int(code, idx)
    letters = {m.group(1).lower() for m in _DEV_LETTER.finditer(expr)}
    if len(letters) == 1:
        return letters.pop()
    return None


def _loop_values(header: str, code: str, env: dict[str, str]) -> tuple[str, list[int]] | None:
    parts = _subst_header(header, env).split(";")
    if len(parts) != 3:
        return None
    init = re.search(r"(\w+)\s*=\s*(.+)$", parts[0].strip(), re.DOTALL)
    if not init:
        return None
    var = init.group(1)
    cond = re.fullmatch(rf"\s*{var}\s*(<=|<|>=|>|!=)\s*(.+?)\s*", parts[1], re.DOTALL)
    if not cond:
        return None
    start = _int_of(init.group(2), code)
    bound = _int_of(cond.group(2), code)
    if start is None or bound is None:
        return None
    step = parts[2]
    if re.search(rf"{var}\s*\+\+|\+\+\s*{var}|{var}\s*\+=\s*1\b", step):
        stop = bound + 1 if cond.group(1) == "<=" else bound
        values = list(range(start, stop))
    elif re.search(rf"{var}\s*--|--\s*{var}|{var}\s*-=\s*1\b", step):
        stop = bound - 1 if cond.group(1) == ">=" else bound
        values = list(range(start, stop, -1))
    else:
        return None
    return (var, values) if len(values) <= 16 else None


def _subst_header(header: str, env: dict[str, str]) -> str:
    """Substitute outer loop variables, but not the header's own variable."""
    own = re.search(r"(\w+)\s*=", header.split(";")[0])
    inner_env = {k: v for k, v in env.items() if not own or k != own.group(1)}
    return _subst(header, inner_env)


def _first_arg(text: str, call_paren: int) -> tuple[str, str]:
    """(first argument, all arguments) of the call whose ``(`` is at call_paren."""
    args = text[call_paren + 1 : _match_close(text, call_paren, "(", ")") - 1]
    depth, cut = 0, len(args)
    for i, ch in enumerate(args):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            cut = i
            break
    return args[:cut], args


def _locals_env(text: str, upto: int, start: int) -> dict[str, str]:
    """Local assignments ``x = expr;`` in text[start:upto] (latest wins)."""
    env: dict[str, str] = {}
    for m in re.finditer(r"(?<![\w.>\]])(\w+)\s*=(?!=)\s*([^;]+);", text[start:upto]):
        if "pm_device_action_run" not in m.group(2):
            env[m.group(1)] = m.group(2)
    return env


def _action_sites(text: str, action: str) -> list[tuple[int, str]]:
    sites = []
    for m in re.finditer(r"\bpm_device_action_run\s*\(", text):
        first, args = _first_arg(text, m.end() - 1)
        if action in args:
            sites.append((m.start(), first))
    return sites


def _resolve_site(text, pos, first, code, bodies, env, region=(0, None)):
    """Device letters for one call site, expanding the loops around it.

    Only loops inside ``region`` are expanded; loops outside it come from env.
    """
    lo, hi = region
    hi = len(text) if hi is None else hi
    loops = [(h, b0, b1) for h, b0, b1 in _fors(text) if b0 <= pos < b1 and lo <= b0 and b1 <= hi]
    loops.sort(key=lambda x: x[1])

    def expand(level: int, env: dict[str, str]) -> list[str] | None:
        if level == len(loops):
            scope_start = loops[-1][1] if loops else lo
            local = _locals_env(text, pos, scope_start)
            expr = _subst(first, {**local, **env} if local else env)
            letter = _dev_letter(expr, code, bodies)
            return None if letter is None else [letter]
        lv = _loop_values(loops[level][0], code, env)
        if lv is None:
            return None
        var, values = lv
        out: list[str] = []
        for v in values:
            got = expand(level + 1, {**env, var: str(v)})
            if got is None:
                return None
            out += got
        return out

    return expand(0, dict(env))


def _main_sequence(body, action, code, bodies):
    """Device order of the non-error-path ``action`` calls in ``body``."""
    regions = _err_regions(body)
    seq: list[str] = []
    for pos, first in _action_sites(body, action):
        if any(t0 <= pos < t1 for t0, t1 in regions):
            continue
        got = _resolve_site(body, pos, first, code, bodies, {})
        if got is None:
            return None
        seq += got
    return seq or None


def _rollback_problems(body, code, bodies) -> list[str] | None:
    """For each failing suspend, compare its rollback with reverse(suspended)."""
    regions = _err_regions(body)
    ifs = list(_ifs(body))
    problems: list[str] = []
    done: list[str] = []
    for pos, first in _action_sites(body, "PM_DEVICE_ACTION_SUSPEND"):
        if any(t0 <= pos < t1 for t0, t1 in regions):
            continue
        loops = sorted(
            [(h, b0, b1) for h, b0, b1 in _fors(body) if b0 <= pos < b1], key=lambda x: x[1]
        )
        if len(loops) > 1:
            return None
        # the error branch of this call: an err-if whose condition holds the
        # call, or the first err-if after it.
        branch = None
        for cond, c0, t0, t1, _e0, _e1 in ifs:
            if not _is_err_cond(cond):
                continue
            if c0 <= pos < t0 or (t0 > pos and (not loops or t1 <= loops[0][2])):
                branch = (t0, t1)
                break
        # A branch that only breaks out of the suspend loop defers the
        # rollback to an error check after the loop (``if (ret < 0) { for
        # (j = done; j > 0; j--) resume(order[j - 1]); }``); judge that one,
        # with a success counter (``done++``) worth the suspends completed.
        counter = None
        if loops and branch is not None:
            btext = body[branch[0] : branch[1]]
            if (
                re.search(r"\bbreak\s*;", _top_level_text(btext))
                and not _action_sites(btext, "PM_DEVICE_ACTION_RESUME")
                and not re.search(r"\bgoto\b", btext)
            ):
                after = [
                    (t0, t1) for cond, c0, t0, t1, _e0, _e1 in ifs
                    if _is_err_cond(cond) and c0 >= loops[0][2]
                ]
                branch = after[0] if after else None
                inc = re.search(
                    r"(?:\+\+\s*(\w+)|\b(\w+)\s*\+\+|\b(\w+)\s*\+=\s*1\b)",
                    body[pos : loops[0][2]],
                )
                if inc:
                    counter = next(g for g in inc.groups() if g)
        if loops:
            lv = _loop_values(loops[0][0], code, {})
            if lv is None:
                return None
            var, values = lv
            envs = [{var: str(v)} for v in values]
            if counter and counter != var:
                envs = [{**e, counter: str(k)} for k, e in enumerate(envs)]
        else:
            envs = [{}]
        for env in envs:
            expr = _subst(first, {**_locals_env(body, pos, loops[0][1] if loops else 0), **env})
            letter = _dev_letter(expr, code, bodies)
            if letter is None:
                return None
            expected = list(reversed(done))
            actual: list[str] = []
            if branch is not None:
                region_text = body[branch[0] : branch[1]]
                for rpos, rfirst in _action_sites(body, "PM_DEVICE_ACTION_RESUME"):
                    if branch[0] <= rpos < branch[1]:
                        got = _resolve_site(body, rpos, rfirst, code, bodies, env, branch)
                        if got is None:
                            return None
                        actual += got
                gotos = re.findall(r"\bgoto\s+(\w+)\s*;", region_text)
                label = None
                if gotos:
                    label = re.search(rf"\b{gotos[0]}\s*:", body)
                    if not label:
                        return None
                    for rpos, rfirst in _action_sites(body, "PM_DEVICE_ACTION_RESUME"):
                        if rpos > label.end():
                            got = _resolve_site(body, rpos, rfirst, code, bodies, env)
                            if got is None:
                                return None
                            actual += got
                if not actual and expected:
                    tail = region_text
                    if gotos and label:
                        tail += body[label.end():]
                    helpers = [
                        c for c in re.findall(r"\b(\w+)\s*\(", tail)
                        if c in bodies and c not in ("printk", "printf")
                    ]
                    if helpers:
                        return None  # rollback delegated to a helper
            actual = [x for x in actual if x != letter]
            if actual != expected:
                problems.append(
                    f"dev_{letter} fails: rollback resumes {actual or 'nothing'}, needs {expected}"
                )
            done.append(letter)
    return problems


def _resume_guard_problems(body: str, sites: list[int] | None = None) -> list[str]:
    """Main-path RESUME calls (or the given call ``sites``) not gated by a
    per-device state condition."""
    regions = _err_regions(body)
    ifs = list(_ifs(body))
    if sites is None:
        sites = [p for p, _f in _action_sites(body, "PM_DEVICE_ACTION_RESUME")]
    sites = [p for p in sites if not any(t0 <= p < t1 for t0, t1 in regions)]
    loops = list(_fors(body))
    problems = []
    for k, pos in enumerate(sites):
        scope = max([b0 for _h, b0, b1 in loops if b0 <= pos < b1], default=0)
        prev = max([p for p in sites[:k] if p >= scope], default=scope)
        gated = False
        for cond, _c0, t0, t1, e0, e1 in ifs:
            if _is_err_cond(cond) or not re.search(r"\b[a-z_]\w*\b", cond):
                continue
            if t0 <= pos < t1 or (e0 != -1 and e0 <= pos < e1):
                gated = True
            elif prev <= t0 and t1 <= pos and re.search(
                r"\b(return|continue|goto|break)\b", _top_level_text(body[t0:t1])
            ):
                gated = True
        if not gated and _prechecked_by_loop(body, pos, ifs):
            gated = True
        if not gated:
            problems.append(f"resume call #{k + 1}")
    return problems


def _prechecked_by_loop(body: str, pos: int, ifs: list) -> bool:
    """The resume at ``pos`` runs in a loop that an earlier loop with the same
    header has already walked, leaving the function (return/goto) when a
    device's state check fails: every device is checked before any resume.

    The earlier loop must test the very device expression the resume acts on
    (``order[i]``), and its exit must be a return/goto, not break/continue.
    """
    loops = []
    for m in re.finditer(r"\bfor\s*\(", body):
        close = _match_close(body, m.end() - 1, "(", ")")
        b0, b1 = _block_span(body, close)
        loops.append((re.sub(r"\s+", "", body[m.end() : close - 1]), m.start(), b0, b1))
    inner = [lp for lp in loops if lp[2] <= pos < lp[3]]
    if not inner:
        return False
    header, for_start, _b0, _b1 = max(inner, key=lambda lp: lp[2])
    paren = body.find("(", pos)
    dev_expr = re.sub(r"\s+", "", _first_arg(body, paren)[0])
    if not dev_expr:
        return False
    for h, _s, c0, c1 in loops:
        if h != header or c1 > for_start:
            continue
        for cond, _c, t0, t1, _e0, _e1 in ifs:
            if not (c0 <= t0 and t1 <= c1) or _is_err_cond(cond):
                continue
            if not re.search(r"\b[a-z_]\w*\b", cond):
                continue
            if dev_expr not in re.sub(r"\s+", "", body[c0:t0]):
                continue
            if re.search(r"\b(?:return|goto)\b", _top_level_text(body[t0:t1])):
                return True
    return False


def _state_guard_names(body: str) -> list[list[str]]:
    """Identifiers of each non-error if-condition in resume_all."""
    names = []
    local = set(re.findall(
        r"\b(?:int|bool|unsigned|enum\s+\w+|\w+_t|struct\s+\w+\s*\*?)\s+\*?\s*(\w+)\s*[=;\[]", body
    ))
    local |= {h.split("=")[0].split()[-1] for h, _b0, _b1 in _fors(body) if "=" in h.split(";")[0]}
    for cond, *_ in _ifs(body):
        if _is_err_cond(cond):
            continue
        ids = [i for i in re.findall(r"\b([a-z_]\w*)\b", cond) if i not in local]
        if ids:
            names.append(ids)
    return names


def _expand_state_helpers(
    ids: list[str], bodies: dict[str, str], depth: int = 2
) -> list[str]:
    """Add the identifiers a state-query helper (``is_suspended(dev)``) reads
    in its return expressions and conditions, so the state behind the helper
    is what must be recorded."""
    out = list(ids)
    for name in ids:
        body = bodies.get(name)
        if body is None or depth == 0 or name == "pm_device_action_run":
            continue
        exprs = re.findall(r"\breturn\b([^;]*);", body)
        exprs += [cond for cond, *_ in _ifs(body)]
        found = [i for e in exprs for i in re.findall(r"\b([a-z_]\w*)\b", e)]
        deeper = _expand_state_helpers(found, bodies, depth - 1)
        out += [i for i in deeper if i not in out]
    return out


def _sets_suspended(code_outside: str, name: str) -> bool:
    for m in re.finditer(
        rf"\b{re.escape(name)}\b(?:\s*\[[^\]]*\]|\s*(?:\.|->)\s*\w+)*\s*=(?!=)\s*([^;]+);",
        code_outside,
    ):
        rhs = m.group(1).strip()
        lhs = code_outside[m.start() : m.start(1)]
        if rhs in ("true", "1"):
            if not (_ACTIVE_W.search(lhs) and not _SUSP_W.search(lhs)):
                return True
        elif rhs in ("false", "0"):
            if _ACTIVE_W.search(lhs) and not _SUSP_W.search(lhs):
                return True
        elif _SUSP_W.search(rhs) and not _ACTIVE_W.search(rhs):
            return True
    return False


def _resume_reachers(bodies: dict[str, str]) -> set[str]:
    """Functions that run a RESUME action, directly or through helpers."""
    out = {n for n, b in bodies.items() if _action_sites(b, "PM_DEVICE_ACTION_RESUME")}
    for _ in range(3):
        out |= {
            n for n, b in bodies.items()
            if any(f != n and re.search(rf"\b{f}\s*\(", b) for f in out)
        }
    return out


def _reaches_resume(text: str, reachers: set[str]) -> bool:
    return bool(_action_sites(text, "PM_DEVICE_ACTION_RESUME")) or any(
        re.search(rf"\b{re.escape(n)}\s*\(", text) for n in reachers
    )


def _suspend_helpers(bodies: dict[str, str]) -> set[str]:
    """Functions that run a SUSPEND action themselves (``suspend_one(dev,
    &flag)``), so suspend_all may suspend each device through one of them."""
    return {
        n for n, b in bodies.items()
        if n not in ("suspend_all", "main")
        and _action_sites(b, "PM_DEVICE_ACTION_SUSPEND")
    }


def _suspend_sites(body: str, name: str, helpers: set[str]) -> list[int]:
    """SUSPEND call sites in ``body``: direct, or calls to a suspend helper."""
    sites = [p for p, _f in _action_sites(body, "PM_DEVICE_ACTION_SUSPEND")]
    for helper in helpers - {name}:
        sites += _call_sites(body, helper)
    return sorted(sites)


def _has_rollback(bodies: dict[str, str]) -> bool:
    """Some failed suspend's error branch resumes a device: directly, via a
    helper, or via ``goto`` to a cleanup label whose tail does. The suspend
    may itself go through a helper (``ret = suspend_one(dev_b, &b_off)``)."""
    reach = _resume_reachers(bodies)
    helpers = _suspend_helpers(bodies)
    for _name, body in bodies.items():
        sus = _suspend_sites(body, _name, helpers)
        if not sus:
            continue
        for cond, c0, t0, t1, _e0, _e1 in _ifs(body):
            if not _is_err_cond(cond) or t1 <= sus[0]:
                continue
            branch = body[t0:t1]
            if _reaches_resume(branch, reach):
                return True
            for label in re.findall(r"\bgoto\s+(\w+)\s*;", branch):
                m = re.search(rf"^\s*{label}\s*:(?!:)", body, re.MULTILINE)
                if m and _reaches_resume(body[m.end():], reach):
                    return True
    return False


def _resume_helper_calls(r_body: str, bodies: dict[str, str]) -> dict[str, list[int]]:
    """RESUME-running helpers resume_all calls, with their call sites."""
    calls: dict[str, list[int]] = {}
    for name in _resume_reachers(bodies) - {"resume_all"}:
        sites = [m.start() for m in re.finditer(rf"\b{re.escape(name)}\s*\(", r_body)]
        if sites:
            calls[name] = sites
    return calls


def _resume_state_checked(r_body: str | None, bodies: dict[str, str]) -> bool:
    """Each resume resume_all runs is gated by a per-device state test, in
    resume_all or inside the helper that resumes."""
    if not r_body:
        return False
    direct = [p for p, _f in _action_sites(r_body, "PM_DEVICE_ACTION_RESUME")]
    helpers = _resume_helper_calls(r_body, bodies)
    if not direct and not helpers:
        return False
    if direct and _resume_guard_problems(r_body, direct):
        return False
    for name, sites in helpers.items():
        hb = bodies[name]
        if _action_sites(hb, "PM_DEVICE_ACTION_RESUME") and not _resume_guard_problems(hb):
            continue
        if _resume_guard_problems(r_body, sites):
            return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate multi-device PM ordering and rollback behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Three devices referenced
    # (LLM failure: only two devices, missing the third dependency level)
    device_refs = len(
        set(re.findall(r"\bdev_[a-zA-Z]\b", generated_code))
    )
    has_three_devices = device_refs >= 3
    details.append(
        CheckDetail(
            check_name="three_devices_referenced",
            passed=has_three_devices,
            expected="Three devices referenced (dev_a, dev_b, dev_c or similar)",
            actual=f"device_refs={device_refs}",
            check_type="constraint",
        )
    )

    # Check 2: Suspend called for all three devices
    # (LLM failure: suspending only two of the three devices)
    # Three explicit calls and one loop over the devices are equally correct.
    # The loop form is judged by its trip count, worked out from the loop
    # header with #defines, enum constants and ARRAY_SIZE() resolved: a
    # descending `for (i = N - 1; i >= 0; i--)` over a table of structs, or
    # `for (i = IDX_C; i >= IDX_A; i--)` through a lookup helper, is as good
    # as an ascending `i < 3`. A loop that runs twice, or one that indexes a
    # two-entry table, still fails.
    blanked = _blank_noise(generated_code)
    suspend_sites = [
        m.start()
        for m in re.finditer(r"\bpm_device_action_run\s*\(", blanked)
        if "PM_DEVICE_ACTION_SUSPEND" in blanked[m.end() : blanked.find(";", m.end())]
    ]
    # Suspending each device through one helper (suspend_one(dev, &flag),
    # which holds the only pm_device_action_run) counts the helper's calls.
    bodies = dict(function_bodies(blanked))
    s_helpers = _suspend_helpers(bodies)
    helper_sites = [
        p for h in s_helpers for p in _call_sites(blanked, h)
        if _enclosing_function(blanked, p) not in s_helpers
    ]
    if helper_sites:
        suspend_sites = sorted(
            [
                p for p in suspend_sites
                if _enclosing_function(blanked, p) not in s_helpers
            ]
            + helper_sites
        )
    suspend_call_count = len(suspend_sites)
    loop_trips = [_suspend_loop_trips(blanked, s) for s in suspend_sites]
    loop_ok = any(t is not None and t >= 3 for t in loop_trips)
    has_suspend_all = suspend_call_count >= 3 or loop_ok
    details.append(
        CheckDetail(
            check_name="all_three_devices_suspended",
            passed=has_suspend_all,
            expected="All three devices suspended (three calls, or a loop over a three-device table)",
            actual=f"suspend_calls={suspend_call_count}, loop_trips={loop_trips}",
            check_type="constraint",
        )
    )

    # Check 3: Resume called for all three devices (not just rollback path)
    # (LLM failure: resume_all only resumes one or two devices)
    # RESUME tokens in code (callback case label, rollback, resume_all) or,
    # when resuming goes through one helper (wake(dev, &flag)), three
    # helper calls in resume_all.
    r_body = extract_function_body(blanked, "resume_all")
    resume_call_count = len(re.findall(r"\bPM_DEVICE_ACTION_RESUME\b", blanked))
    helper_resumes = (
        sum(len(v) for v in _resume_helper_calls(r_body, bodies).values())
        + len(_action_sites(r_body, "PM_DEVICE_ACTION_RESUME"))
        if r_body
        else 0
    )
    # One RESUME call inside resume_all() in a loop over the three devices.
    resume_loop_ok = any(
        "PM_DEVICE_ACTION_RESUME" in blanked[m.end() : blanked.find(";", m.end())]
        and _enclosing_function(blanked, m.start()) == "resume_all"
        and (_suspend_loop_trips(blanked, m.start()) or 0) >= 3
        for m in re.finditer(r"\bpm_device_action_run\s*\(", blanked)
    )
    has_resume_all = resume_call_count >= 3 or helper_resumes >= 3 or resume_loop_ok
    details.append(
        CheckDetail(
            check_name="all_three_devices_resumed",
            passed=has_resume_all,
            expected="PM_DEVICE_ACTION_RESUME used >= 3 times (one per device + rollback), or resume_all resumes 3 devices through a helper",
            actual=f"resume_uses={resume_call_count}, resume_all_resumes={helper_resumes}",
            check_type="constraint",
        )
    )

    # Check 4: Error handling / rollback present (resume after failed suspend)
    # (LLM failure: no rollback — partial suspend leaves system in inconsistent state)
    # Structural: an error branch after a suspend resumes something —
    # directly, through a helper, or via goto to a cleanup label. The old
    # regexes demanded `ret`/`< 0`/the word "rollback" and failed goto-style
    # cleanup with `if (err)`, while passing any file that printed
    # "failed ... resume".
    has_rollback = _has_rollback(bodies)
    details.append(
        CheckDetail(
            check_name="rollback_on_failure",
            passed=has_rollback,
            expected="Rollback logic: resume already-suspended devices if a suspend fails",
            actual="present" if has_rollback else "missing (no rollback on partial failure)",
            check_type="constraint",
        )
    )

    # Check 5: State tracking per device checked before resume
    # (LLM failure: resuming devices that were never suspended — ignoring state)
    # Every resume in resume_all (or in the helper it resumes through) sits
    # under a non-error condition. Any flag name counts; the old check
    # demanded the words "suspended"/"state" in an if.
    has_state_check_before_resume = _resume_state_checked(r_body, bodies)
    details.append(
        CheckDetail(
            check_name="state_checked_before_resume",
            passed=has_state_check_before_resume,
            expected="Per-device state checked before resuming (no spurious resume)",
            actual="present" if has_state_check_before_resume else "missing",
            check_type="constraint",
        )
    )

    # Checks 6-11: order, rollback and state tracking, judged on the device
    # sequence each function actually runs (see _dev_letter); a sequence
    # that cannot be resolved statically passes.
    s_body = extract_function_body(blanked, "suspend_all")

    s_seq = _main_sequence(s_body, "PM_DEVICE_ACTION_SUSPEND", blanked, bodies) if s_body else None
    s_ok = s_seq is None or s_seq == ["c", "b", "a"]
    details.append(CheckDetail(
        check_name="suspend_order_dependents_first",
        passed=s_ok,
        expected="suspend_all suspends dev_c, dev_b, dev_a in that order",
        actual=f"order={s_seq}" if s_seq else "not resolved statically",
        check_type="constraint",
    ))

    r_seq = _main_sequence(r_body, "PM_DEVICE_ACTION_RESUME", blanked, bodies) if r_body else None
    r_ok = r_seq is None or r_seq == ["a", "b", "c"]
    details.append(CheckDetail(
        check_name="resume_order_providers_first",
        passed=r_ok,
        expected="resume_all resumes dev_a, dev_b, dev_c in that order",
        actual=f"order={r_seq}" if r_seq else "not resolved statically",
        check_type="constraint",
    ))

    rb = _rollback_problems(s_body, blanked, bodies) if s_body else None
    details.append(CheckDetail(
        check_name="rollback_resumes_suspended_in_reverse",
        passed=not rb,
        expected="a failed suspend resumes every already-suspended device, most recent first",
        actual="ok" if rb == [] else ("not resolved statically" if rb is None else "; ".join(rb)),
        check_type="constraint",
    ))

    # A failed suspend must be reported: no `return 0` inside its error branch.
    swallowed = False
    if s_body:
        for cond, _c0, t0, t1, _e0, _e1 in _ifs(s_body):
            if _is_err_cond(cond) and re.search(
                r"\breturn\s+0\s*;|\breturn\s*;", _top_level_text(s_body[t0:t1])
            ):
                swallowed = True
    details.append(CheckDetail(
        check_name="suspend_failure_propagated",
        passed=not swallowed,
        expected="suspend_all returns a negative code when a suspend fails",
        actual="error branch returns 0" if swallowed else "ok",
        check_type="constraint",
    ))

    unguarded = _resume_guard_problems(r_body) if r_body else []
    details.append(CheckDetail(
        check_name="each_resume_state_checked",
        passed=not unguarded,
        expected="resume_all checks each device was suspended before resuming it",
        actual="ok" if not unguarded else f"unguarded: {unguarded}",
        check_type="constraint",
    ))

    # The state each resume_all guard reads must be set to "suspended"
    # somewhere outside resume_all, or that device is never resumed.
    unset: list[str] = []
    if r_body:
        start = blanked.find(r_body)
        outside = blanked[:start] + blanked[start + len(r_body):]
        for ids in _state_guard_names(r_body):
            ids = _expand_state_helpers(ids, bodies)
            # A flag handed by address to a helper that sets it
            # (suspend_one(dev_b, &dev_b_suspended) -> *flag = true).
            by_ref = [
                name for name in ids
                if re.search(rf"&\s*{re.escape(name)}\b", outside)
                and re.search(r"\*\s*\w+\s*=\s*(?:true|1)\s*;", outside)
            ]
            if not by_ref and not any(_sets_suspended(outside, name) for name in ids):
                unset.append("/".join(ids))
    details.append(CheckDetail(
        check_name="suspended_state_recorded",
        passed=not unset,
        expected="every per-device state resume_all checks is set when the device suspends",
        actual="ok" if not unset else f"never set to suspended: {unset}",
        check_type="constraint",
    ))

    cb = extract_function_body(blanked, "my_pm_action")
    rejects = cb is None or bool(re.search(r"-\s*E[A-Z]+\b", cb))
    details.append(CheckDetail(
        check_name="unsupported_action_rejected",
        passed=rejects,
        expected="my_pm_action returns -ENOTSUP for other actions",
        actual="present" if rejects else "unsupported actions not rejected",
        check_type="constraint",
    ))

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
