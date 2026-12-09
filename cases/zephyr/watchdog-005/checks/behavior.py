"""Behavioral checks for watchdog with thread health monitoring application."""

import ast
import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments, function_bodies


# --- feed-guard analysis --------------------------------------------------
# Which health flags must be set for a wdt_feed() to run.  Every path to a
# feed that runs repeatedly (inside a loop, or from a thread/callback rather
# than main's one-shot setup) is followed through helper calls, enclosing
# if/else blocks and earlier early-exit guards (``if (!ok) continue;``), and
# the conditions are evaluated for the flags they prove *set*.  Locals copied
# from a flag (``h0 = atomic_get(&f0)``, ``was = atomic_set(&f, 0)``) and
# boolean helpers (``if (all_healthy())``) resolve to the flags they read.

_KEYWORDS = {"if", "while", "for", "switch", "return", "sizeof", "do", "else"}


def _fg_blank(code: str) -> str:
    def _blank(match: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    code = blank_comments(code)
    code = re.sub(r"'(?:[^'\\\n]|\\.)*'", _blank, code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', _blank, code)


def _fg_match_back(code: str, close: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(close, -1, -1):
        if code[i] == close_ch:
            depth += 1
        elif code[i] == open_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _fg_match_fwd(code: str, open_pos: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(open_pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _fg_header(code: str, brace: int) -> tuple[str, str]:
    """Classify the block opened at ``brace``: (kind, condition)."""
    j = brace - 1
    while j >= 0 and code[j].isspace():
        j -= 1
    if j >= 0 and code[j] == ")":
        op = _fg_match_back(code, j, "(", ")")
        kw = re.search(r"(\w+)\s*$", code[:op])
        word = kw.group(1) if kw else ""
        cond = code[op + 1 : j]
        if word == "if":
            before = code[: kw.start()].rstrip()
            return ("elseif" if before.endswith("else") else "if", cond)
        if word in ("while", "for", "switch"):
            return ("loop" if word != "switch" else "block", cond)
        return ("func" if word not in _KEYWORDS else "block", word)
    if code[: j + 1].endswith("else"):
        return ("else", "")
    if code[: j + 1].endswith("do"):
        return ("loop", "")
    return ("block", "")


def _fg_prev_if_cond(code: str, else_kw_end: int) -> tuple[str, int]:
    """Condition of the if whose block ends right before an ``else``."""
    j = else_kw_end - len("else") - 1
    while j >= 0 and code[j].isspace():
        j -= 1
    if j < 0:
        return "", -1
    if code[j] == "}":
        op = _fg_match_back(code, j, "{", "}")
        kind, cond = _fg_header(code, op)
        return (cond, op) if kind in ("if", "elseif") else ("", -1)
    # braceless "if (c) stmt; else"
    stmt_start = max(code.rfind(";", 0, j), code.rfind("}", 0, j), code.rfind("{", 0, j))
    m = re.search(r"\bif\s*\(", code[stmt_start + 1 : j])
    if not m:
        return "", -1
    op = stmt_start + 1 + m.end() - 1
    cl = _fg_match_fwd(code, op, "(", ")")
    return code[op + 1 : cl], op


def _fg_enclosing(code: str, pos: int) -> list[tuple[int, int]]:
    """(open, close) of every brace block containing pos, outermost first."""
    spans = []
    for i in range(pos - 1, -1, -1):
        if code[i] == "{":
            close = _fg_match_fwd(code, i, "{", "}")
            if close >= pos:
                spans.append((i, close))
    return spans[::-1]


def _fg_guards(code: str, pos: int) -> tuple[list[tuple[str, bool]], bool, str | None]:
    """Guards (condition, must_be_true) on the path to ``pos`` inside its
    function, whether pos is inside a loop, and the enclosing function."""
    guards: list[tuple[str, bool]] = []
    in_loop = False
    func = None
    spans = _fg_enclosing(code, pos)
    for open_b, _close in spans:
        kind, cond = _fg_header(code, open_b)
        if kind == "func":
            func = cond
        elif kind == "loop":
            in_loop = True
        elif kind == "if":
            guards.append((cond, True))
        elif kind == "elseif":
            guards.append((cond, True))
            else_end = code.rfind("else", 0, open_b) + len("else")
            prev, _ = _fg_prev_if_cond(code, else_end)
            if prev:
                guards.append((prev, False))
        elif kind == "else":
            prev, _ = _fg_prev_if_cond(code, code.rfind("else", 0, open_b + 1) + 4)
            if prev:
                guards.append((prev, False))
    # braceless "if (c) feed(...)" / "else feed(...)"
    stmt_start = max(code.rfind(";", 0, pos), code.rfind("}", 0, pos), code.rfind("{", 0, pos))
    head = code[stmt_start + 1 : pos]
    m = re.match(r"\s*(?:else\s+)?if\s*\(", head)
    if m:
        op = stmt_start + 1 + m.end() - 1
        guards.append((code[op + 1 : _fg_match_fwd(code, op, "(", ")")], True))
    elif re.match(r"\s*else\s*$", head):
        prev, _ = _fg_prev_if_cond(code, stmt_start + 1 + head.index("else") + 4)
        if prev:
            guards.append((prev, False))
    # early exits before pos: "if (c) { ... continue/return/break; }"
    if spans:
        parent_open = spans[-1][0]
        region_start = parent_open
        for open_b, _close in spans:
            if _fg_header(code, open_b)[0] == "loop":
                region_start = open_b
        for m in re.finditer(r"\bif\s*\(", code[region_start:pos]):
            op = region_start + m.end() - 1
            cl = _fg_match_fwd(code, op, "(", ")")
            if cl >= pos:
                continue
            inner = _fg_enclosing(code, op)
            if inner and inner[-1][1] < pos:
                continue  # nested in a block that does not reach pos
            k = cl + 1
            while k < len(code) and code[k].isspace():
                k += 1
            if k < len(code) and code[k] == "{":
                end = _fg_match_fwd(code, k, "{", "}")
                body = code[k:end]
            else:
                end = code.find(";", k)
                body = code[k : end + 1]
            if end >= pos:
                continue
            if re.search(r"\b(?:continue|return|break|goto)\b", body):
                guards.append((code[op + 1 : cl], False))
    return guards, in_loop, func


def _fg_split(expr: str, op: str) -> list[str]:
    parts, depth, cur, i = [], 0, "", 0
    while i < len(expr):
        ch = expr[i]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if depth == 0 and expr.startswith(op, i):
            parts.append(cur)
            cur = ""
            i += len(op)
            continue
        cur += ch
        i += 1
    parts.append(cur)
    return [p.strip() for p in parts]


def _fg_strip_parens(expr: str) -> str:
    expr = expr.strip()
    while expr.startswith("(") and _fg_match_fwd(expr, 0, "(", ")") == len(expr) - 1:
        expr = expr[1:-1].strip()
    return expr


class _FlagModel:
    def __init__(self, code: str, flags: set[str]):
        self.code = code
        self.flags = flags
        self.bodies = dict(function_bodies(code))
        self.aliases: dict[str, list[str]] = {}
        for m in re.finditer(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*=(?!=)\s*([^;]+);", code):
            name, rhs = m.group(1), m.group(2)
            if name in flags:
                continue
            if self._flags_in(rhs):
                self.aliases.setdefault(name, []).append(rhs)

    def _flags_in(self, text: str) -> set[str]:
        return {f for f in self.flags if re.search(rf"\b{re.escape(f)}\b", text)}

    def _sense(self, atom: str) -> tuple[int, set[str]]:
        """(+1 if atom true means flags set, -1 if it means clear, 0) and the flags."""
        atom = _fg_strip_parens(atom)
        cmp = re.fullmatch(r"(.+?)\s*(==|!=|>=|<=|(?<!-)>|<)\s*(.+)", atom, re.DOTALL)
        if cmp:
            lhs, op, rhs = cmp.groups()
            if re.fullmatch(r"\w+", lhs.strip()) and not self._flags_in(lhs) and not lhs.strip() in self.aliases:
                lhs, rhs = rhs, lhs
                op = {">": "<", "<": ">", ">=": "<=", "<=": ">="}.get(op, op)
            sense, names = self._sense(lhs)
            lit = rhs.strip().rstrip("uUlL")
            zero = lit in ("0", "false", "NULL")
            one = lit in ("1", "true") or re.fullmatch(r"[1-9]\d*", lit) is not None
            if op == "==":
                sign = -1 if zero else (1 if one else 0)
            elif op == "!=":
                sign = 1 if zero else (-1 if one else 0)
            elif op in (">", ">="):
                sign = 1 if (zero and op == ">") or (one and op == ">=") else 0
            elif op in ("<", "<="):
                sign = -1 if (one and op == "<") or (zero and op == "<=") else 0
            else:
                sign = 0
            return sense * sign, names
        if atom.startswith("!"):
            sense, names = self._sense(atom[1:])
            return -sense, names
        call = re.fullmatch(r"(\w+)\s*\((.*)\)", atom, re.DOTALL)
        if call:
            fn, args = call.groups()
            if fn.startswith("atomic_") or fn in ("READ_ONCE", "__atomic_load_n"):
                names = self._flags_in(args)
                return (1 if names else 0), names
            if fn in self.bodies:
                rets = re.findall(r"\breturn\s+([^;]+);", self.bodies[fn])
                if len(rets) == 1:
                    return self._sense_expr(rets[0])
                names = self._alias_flags(self.bodies[fn])
                return (1 if names else 0), names
            return 0, set()
        if re.fullmatch(r"[A-Za-z_]\w*", atom):
            if atom in self.flags:
                return 1, {atom}
            if atom in self.aliases:
                rhs = self.aliases[atom]
                if len(rhs) == 1:
                    return self._sense_expr(rhs[0])
                # accumulator ("ok = false" under a flag test): trust it
                names = set().union(*(self._flags_in(r) for r in rhs))
                return 1, names
            acc = self._accumulator(atom)
            if acc:
                return 1, acc
        return 0, set()

    def _alias_flags(self, text: str) -> set[str]:
        names = self._flags_in(text)
        for a, rhs in self.aliases.items():
            if re.search(rf"\b{re.escape(a)}\b", text):
                names |= set().union(*(self._flags_in(r) for r in rhs))
        return names

    def _accumulator(self, name: str) -> set[str]:
        """``ok = false`` assigned under conditions that read flags."""
        names: set[str] = set()
        for m in re.finditer(rf"\b{re.escape(name)}\s*=\s*(?:false|0)\s*;", self.code):
            for cond, _ in _fg_guards(self.code, m.start())[0]:
                names |= self._alias_flags(cond)
        return names

    def _sense_expr(self, expr: str) -> tuple[int, set[str]]:
        proven = self.proves(expr, True)
        if proven:
            return 1, proven
        proven = self.proves(expr, False)
        if proven:
            return -1, proven
        return 0, set()

    def proves(self, expr: str, truth: bool, depth: int = 0) -> set[str]:
        """Flags proven set when ``expr`` evaluates to ``truth``."""
        expr = _fg_strip_parens(expr)
        if depth > 8 or not expr:
            return set()
        ors = _fg_split(expr, "||")
        if len(ors) > 1:
            sets = [self.proves(p, truth, depth + 1) for p in ors]
            return set().union(*sets) if not truth else set.intersection(*sets)
        ands = _fg_split(expr, "&&")
        if len(ands) > 1:
            sets = [self.proves(p, truth, depth + 1) for p in ands]
            return set().union(*sets) if truth else set.intersection(*sets)
        if expr.startswith("!") and not expr.startswith("!="):
            return self.proves(expr[1:], not truth, depth + 1)
        sense, names = self._sense(expr)
        if sense == 0:
            return set()
        return names if (sense > 0) == truth else set()


def feed_paths(code: str, flags: set[str], api: str = "wdt_feed") -> list[set[str]]:
    """For every repeatedly-run path to ``api``: the flags it proves set."""
    blanked = _fg_blank(code)
    model = _FlagModel(blanked, flags)
    results: list[set[str]] = []

    def walk(pos: int, acc: list[tuple[str, bool]], looped: bool, depth: int) -> None:
        guards, in_loop, func = _fg_guards(blanked, pos)
        acc = acc + guards
        looped = looped or in_loop
        callers = []
        if func and depth < 3:
            for m in re.finditer(rf"\b{re.escape(func)}\s*\(", blanked):
                before = blanked[: m.start()].rstrip()
                if re.search(r"[\w*]$", before) and not re.search(r"\b(?:return|else)$", before):
                    continue
                callers.append(m.start())
        if callers:
            for c in callers:
                walk(c, acc, looped, depth + 1)
            return
        if not looped and func == "main":
            return  # one-shot feed during setup
        proven: set[str] = set()
        for cond, truth in acc:
            proven |= model.proves(cond, truth)
        results.append(proven)

    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", blanked):
        before = blanked[: m.start()].rstrip()
        if re.search(r"[\w*]$", before) and not re.search(r"\b(?:return|else)$", before):
            continue
        walk(m.start(), [], False, 0)
    return results


def _health_flags(code: str) -> set[str]:
    """Variables a thread sets to "alive" (``x = 1``/``true``, atomic set/inc)."""
    clean = _fg_blank(code)
    flags = set(re.findall(r"\b([A-Za-z_]\w*)\s*=\s*(?:1|true)\s*;", clean))
    flags |= set(re.findall(r"\batomic_(?:set|inc|or|set_bit)\s*\(\s*&\s*(\w+)", clean))
    flags |= set(re.findall(r"\batomic_t\s+(\w+)", clean))
    return flags


_ZERO = r"(?:0|false)"


def _flag_cleared(code: str, flag: str) -> bool:
    """``flag`` reset to 0 inside some function (plain store or atomic op)."""
    f = re.escape(flag)
    pat = (
        rf"(?<![=!<>])\b{f}\s*=\s*{_ZERO}\s*;"
        rf"|\batomic_(?:set|and)\s*\(\s*&\s*{f}\s*,\s*{_ZERO}\s*\)"
        rf"|\batomic_clear\s*\(\s*&\s*{f}\s*\)"
        rf"|\batomic_cas\s*\(\s*&\s*{f}\s*,[^,;]+,\s*{_ZERO}\s*\)"
        rf"|\batomic_(?:test_and_)?clear_bit\s*\(\s*&\s*{f}\b"
    )
    return any(re.search(pat, body) for _name, body in function_bodies(code))


def _runs_in_loop(code: str, pos: int, depth: int = 0) -> bool:
    """pos sits in a loop body, directly or through a helper called in one."""
    _guards, in_loop, func = _fg_guards(code, pos)
    if in_loop:
        return True
    if not func or depth >= 2:
        return False
    for m in re.finditer(rf"\b{re.escape(func)}\s*\(", code):
        before = code[: m.start()].rstrip()
        if re.search(r"[\w*]$", before) and not re.search(r"\b(?:return|else)$", before):
            continue  # the definition / a prototype
        if _runs_in_loop(code, m.start(), depth + 1):
            return True
    return False


def _flag_set_in_loop(code: str, flag: str) -> bool:
    """``flag`` set to non-zero repeatedly (inside a loop, maybe via a helper)."""
    f = re.escape(flag)
    pat = (
        rf"(?<![=!<>])\b{f}\s*=\s*(?!{_ZERO}\s*;)[^;=]+;"
        rf"|\batomic_(?:set|or)\s*\(\s*&\s*{f}\s*,\s*(?!{_ZERO}\s*\))"
        rf"|\batomic_(?:inc|set_bit)\s*\(\s*&\s*{f}\b"
    )
    return any(_runs_in_loop(code, m.start()) for m in re.finditer(pat, code))


# --- Watchdog timing relations (feed period vs timeout) ---------------------
# A watchdog fed more slowly than its timeout resets the board in normal
# operation. These helpers compare the two as values: #defines, const
# variables, constant expressions, K_MSEC/K_SECONDS/k_msleep arguments and
# install-helper parameters are resolved; anything unresolvable is ignored, so
# the relation can only fail on code whose timing is provably wrong.
#
# A feed site's period lower bound is the sum of the sleeps that run on every
# iteration of its innermost loop (top level of the loop body, before any
# `continue`), raised by a recognised rate guard around the feed: a counter
# test (`n % N == 0`, counter bumped once per iteration -> N iterations), an
# elapsed-time test (`now - last >= P`, `last` updated in the block) or a
# deadline (`now >= next`, `next += P` in the block). Feeds driven from timer
# or work callbacks are not modelled (the relation is then skipped).

_WT_CAST = re.compile(
    r"\(\s*(?:const\s+)?(?:unsigned\s+|signed\s+)?"
    r"(?:u?int(?:8|16|32|64)_t|int|long(?:\s+long)?|unsigned|size_t|k_ticks_t)\s*\)"
)
_WT_BUILTIN = {"MSEC_PER_SEC": 1000, "USEC_PER_MSEC": 1000, "USEC_PER_SEC": 1000000}
_WT_OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a // b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}
_WT_SCALE = {
    "K_MSEC": 1.0, "K_SECONDS": 1000.0, "K_USEC": 0.001, "K_MINUTES": 60000.0,
    "K_HOURS": 3600000.0, "SYS_TIMEOUT_MS": 1.0,
}
_WT_SLEEP = re.compile(r"\b(k_msleep|k_sleep|k_usleep|k_busy_wait)\s*\(")
_WT_CALLBACK_APIS = (
    r"K_TIMER_DEFINE|k_timer_init|K_WORK_DEFINE|K_WORK_DELAYABLE_DEFINE"
    r"|k_work_init|k_work_init_delayable|IRQ_CONNECT|IRQ_DIRECT_CONNECT"
)


def _wt_blank(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code
    )


def _wt_close(code: str, open_pos: int) -> int:
    """Index of the bracket matching the one at open_pos (or len(code))."""
    pair = {"(": ")", "{": "}", "[": "]"}
    open_ch = code[open_pos]
    close_ch = pair[open_ch]
    depth = 0
    for i in range(open_pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _wt_split_args(text: str) -> list[str]:
    """Split a comma-separated argument text at top level."""
    args, cur, depth = [], "", 0
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        args.append(cur.strip())
    return args


def _wt_calls(code: str, name: str) -> list[tuple[int, list[str]]]:
    """(offset, args) of every call of ``name`` (definitions/prototypes skipped)."""
    out = []
    for m in re.finditer(rf"\b{re.escape(name)}\s*\(", code):
        before = code[: m.start()].rstrip()
        if re.search(r"[\w*]$", before) and not re.search(r"\b(?:return|else)$", before):
            continue
        close = _wt_close(code, m.end() - 1)
        out.append((m.start(), _wt_split_args(code[m.end():close])))
    return out


def _wt_value_text(code: str, name: str) -> str | None:
    """Text a named constant stands for (#define, const variable or enum)."""
    n = re.escape(name)
    m = re.search(rf"^[ \t]*#[ \t]*define[ \t]+{n}[ \t]+([^\n]+)", code, re.MULTILINE)
    if m:
        return m.group(1).strip()
    m = re.search(rf"\bconst\b[^;=(){{}}]*\b{n}\s*=\s*([^;]+);", code)
    if m:
        return m.group(1).strip()
    for e in re.finditer(r"\benum\b[^{;]*\{([^}]*)\}", code):
        m = re.search(rf"\b{n}\s*=\s*([^,]+)", e.group(1))
        if m:
            return m.group(1).strip()
    return None


def _wt_int(code: str, expr: str, depth: int = 6) -> int | None:
    """Integer value of a C constant expression (macros/consts expanded)."""
    if depth < 0 or expr is None:
        return None
    expr = _WT_CAST.sub("", expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    expr = re.sub(r"\b0[xX][0-9a-fA-F]+\b", lambda m: str(int(m.group(0), 16)), expr)
    if re.search(r"\bfalse\b", expr):
        expr = re.sub(r"\bfalse\b", "0", expr)
    if re.search(r"\btrue\b", expr):
        expr = re.sub(r"\btrue\b", "1", expr)

    def _expand(m: "re.Match[str]") -> str:
        name = m.group(0)
        if name in _WT_BUILTIN:
            return str(_WT_BUILTIN[name])
        value = _wt_int(code, _wt_value_text(code, name) or "", depth - 1)
        return "None" if value is None else f"({value})"

    expr = re.sub(r"\b[A-Za-z_]\w*\b", _expand, expr).strip()
    if not expr:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def _walk(node):
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = _walk(node.operand)
            return None if inner is None else (-inner if isinstance(node.op, ast.USub) else inner)
        if isinstance(node, ast.BinOp) and type(node.op) in _WT_OPS:
            left, right = _walk(node.left), _walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                return None
            return _WT_OPS[type(node.op)](left, right)
        return None

    return _walk(tree)


def _wt_timeout_ms(code: str, arg: str, depth: int = 4) -> float | None:
    """Milliseconds of a k_timeout_t expression; None if unknown or K_FOREVER."""
    arg = arg.strip()
    while arg.startswith("(") and _wt_close(arg, 0) == len(arg) - 1:
        arg = arg[1:-1].strip()
    if arg == "K_NO_WAIT":
        return 0.0
    m = re.fullmatch(r"(\w+)\s*\((.*)\)", arg, re.DOTALL)
    if m and m.group(1) in _WT_SCALE:
        value = _wt_int(code, m.group(2))
        return None if value is None else value * _WT_SCALE[m.group(1)]
    if depth > 0 and re.fullmatch(r"[A-Za-z_]\w*", arg):
        text = _wt_value_text(code, arg)
        if text:
            return _wt_timeout_ms(code, text, depth - 1)
    return None


def _wt_sleep_ms(code: str, api: str, args: list[str]) -> float | None:
    if not args:
        return None
    if api == "k_sleep":
        return _wt_timeout_ms(code, args[0])
    value = _wt_int(code, args[0])
    if value is None:
        return None
    return float(value) if api == "k_msleep" else value / 1000.0


def _wt_functions(code: str) -> list[tuple[str, list[str], int, int]]:
    """(name, parameter names, body start, body end) of each function."""
    sig = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^;{]*?)\)\s*\{", re.MULTILINE | re.DOTALL)
    out = []
    for m in sig.finditer(code):
        if m.group(1) in ("if", "for", "while", "switch"):
            continue
        params = [(re.findall(r"(\w+)\s*(?:\[[^\]]*\])?\s*$", p.strip()) or [""])[0] for p in m.group(2).split(",")]
        out.append((m.group(1), params, m.end() - 1, _wt_close(code, m.end() - 1)))
    return out


def _wt_loops(code: str) -> list[dict]:
    """Every for/while/do loop: header text and body span."""
    loops = []
    for m in re.finditer(r"\b(for|while)\s*\(|\bdo\b", code):
        header = ""
        pos = m.end()
        if m.group(1):
            close = _wt_close(code, m.end() - 1)
            header = code[m.end():close]
            pos = close + 1
        while pos < len(code) and code[pos].isspace():
            pos += 1
        if pos >= len(code) or code[pos] == ";":
            continue
        if code[pos] == "{":
            end = _wt_close(code, pos)
        else:
            end = code.find(";", pos)
            end = len(code) if end == -1 else end
        loops.append({"kw": m.group(1) or "do", "header": header, "start": pos, "end": end})
    return loops


def _wt_innermost_loop(loops: list[dict], pos: int) -> dict | None:
    inside = [lp for lp in loops if lp["start"] < pos <= lp["end"]]
    return min(inside, key=lambda lp: lp["end"] - lp["start"]) if inside else None


def _wt_open_blocks(code: str, start: int, pos: int) -> list[int]:
    """Unclosed '{' offsets strictly between start and pos (outermost first)."""
    stack = []
    for i in range(start + 1, pos):
        if code[i] == "{":
            stack.append(i)
        elif code[i] == "}" and stack:
            stack.pop()
    return stack


def _wt_stmt_prefix(code: str, start: int, pos: int) -> str:
    """Text of the statement containing pos, from its start up to pos."""
    i = pos - 1
    depth = 0
    while i > start:
        ch = code[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth -= 1
        elif depth == 0 and ch in ";{}":
            break
        i -= 1
    return code[i + 1:pos]


_WT_CONTROL = re.compile(r"^\s*(?:else\b|if\s*\(|case\b|default\b|for\s*\(|while\s*\(|switch\s*\(|do\b)")


def _wt_top_level(code: str, loop: dict, pos: int, loops: list[dict]) -> bool:
    """pos runs on every iteration of loop (no enclosing block or control)."""
    if any(lp is not loop and loop["start"] < lp["start"] < pos <= lp["end"] for lp in loops):
        return False
    if _wt_open_blocks(code, loop["start"], pos):
        return False
    return not _WT_CONTROL.search(_wt_stmt_prefix(code, loop["start"], pos))


def _wt_loop_floor(code: str, loop: dict, loops: list[dict]) -> float:
    """Sleep time every iteration of loop certainly spends (ms)."""
    body_end = loop["end"]
    cont = re.compile(r"\b(?:continue|goto)\b")
    for m in cont.finditer(code, loop["start"], loop["end"]):
        if _wt_innermost_loop(loops, m.start()) is loop:
            body_end = m.start()
            break
    total = 0.0
    for m in _WT_SLEEP.finditer(code, loop["start"], body_end):
        if not _wt_top_level(code, loop, m.start(), loops):
            continue
        close = _wt_close(code, m.end() - 1)
        ms = _wt_sleep_ms(code, m.group(1), _wt_split_args(code[m.end():close]))
        total += ms or 0.0
    return total


def _wt_loop_ceiling(code: str, loop: dict, loops: list[dict], helpers: set[str]) -> float | None:
    """Total sleep of one iteration (all branches) or None if not bounded."""
    body = code[loop["start"]:loop["end"]]
    if any(loop["start"] < lp["start"] < loop["end"] and _WT_SLEEP.search(code, lp["start"], lp["end"]) for lp in loops):
        return None
    total = 0.0
    spans = []
    for m in _WT_SLEEP.finditer(code, loop["start"], loop["end"]):
        close = _wt_close(code, m.end() - 1)
        ms = _wt_sleep_ms(code, m.group(1), _wt_split_args(code[m.end():close]))
        if ms is None:
            return None
        total += ms
        spans.append((m.start(), close))
    rest = "".join(ch for i, ch in enumerate(body, loop["start"]) if not any(a <= i <= b for a, b in spans))
    if re.search(r"\bK_(?:MSEC|SECONDS|USEC|MINUTES|HOURS|FOREVER|TICKS)\b|\bSYS_TIMEOUT_MS\b", rest):
        return None
    if any(re.search(rf"\b{re.escape(h)}\s*\(", rest) for h in helpers):
        return None
    return total


def _wt_guards(code: str, loop: dict, pos: int) -> list[tuple[str, str]]:
    """(condition, guarded text) of each if around pos inside loop."""
    guards = []
    for brace in _wt_open_blocks(code, loop["start"], pos):
        head = _wt_stmt_prefix(code, loop["start"], brace)
        m = re.search(r"\bif\s*\(", head)
        if m:
            hs = brace - len(head) + m.end() - 1
            cond = code[hs + 1:_wt_close(code, hs)]
            guards.append((cond, code[brace:_wt_close(code, brace)]))
    prefix = _wt_stmt_prefix(code, loop["start"], pos)
    m = re.search(r"\bif\s*\(", prefix)
    if m:
        hs = pos - len(prefix) + m.end() - 1
        stmt_end = code.find(";", pos)
        guards.append((code[hs + 1:_wt_close(code, hs)], code[pos:stmt_end + 1]))
    return guards


def _wt_counter_once(code: str, loop: dict, loops: list[dict], var: str) -> bool:
    """var is advanced by exactly one on every iteration of loop."""
    v = re.escape(var)
    bump = rf"(?:\+\+\s*{v}\b|\b{v}\s*\+\+|\b{v}\s*\+=\s*1\b|\b{v}\s*=\s*{v}\s*\+\s*1\b)"
    in_header = len(re.findall(bump, loop["header"].split(";")[-1])) if loop["kw"] == "for" else 0
    body = [loop["start"] + m.start() for m in re.finditer(bump, code[loop["start"]:loop["end"]])]
    if in_header + len(body) != 1:
        return False
    if in_header:
        return True
    pos = body[0]
    if any(lp is not loop and loop["start"] < lp["start"] < pos <= lp["end"] for lp in loops):
        return False
    if _wt_open_blocks(code, loop["start"], pos):
        return False
    prefix = _wt_stmt_prefix(code, loop["start"], pos)
    return not _WT_CONTROL.search(prefix) or bool(re.match(r"\s*if\s*\(", prefix))


def _wt_guard_period(code: str, loop: dict, loops: list[dict], cond: str, block: str, floor: float) -> float:
    """Lower bound (ms) on the spacing a rate guard imposes, 0 if none."""
    best = 0.0
    num = r"(\w+|\([^()]*\))"
    for m in re.finditer(
        rf"(?:\+\+\s*)?\(?\s*(\w+)\s*(?:\+\+)?\s*%\s*{num}\s*\)?\s*==\s*0\b"
        rf"|\b0\s*==\s*\(?\s*(\w+)\s*%\s*{num}"
        rf"|!\s*\(\s*(?:\+\+\s*)?(\w+)\s*(?:\+\+)?\s*%\s*{num}\s*\)",
        cond,
    ):
        var = m.group(1) or m.group(3) or m.group(5)
        n = _wt_int(code, m.group(2) or m.group(4) or m.group(6))
        if n and n > 0 and _wt_counter_once(code, loop, loops, var):
            best = max(best, n * floor)
    for m in re.finditer(r"\(?\s*(\w+(?:\s*\(\s*\))?)\s*-\s*(\w+)\s*\)?\s*(>=|>)\s*([^&|?;]+)", cond):
        p = _wt_int(code, m.group(4).strip().rstrip(")"))
        if p and re.search(rf"\b{re.escape(m.group(2))}\s*\+?=", block):
            best = max(best, float(p))
    for m in re.finditer(r"\b(\w+(?:\s*\(\s*\))?)\s*(>=|>|<=|<)\s*(\w+(?:\s*\(\s*\))?)", cond):
        nxt = m.group(3) if m.group(2).startswith(">") else m.group(1)
        if not re.fullmatch(r"[A-Za-z_]\w*", nxt):
            continue
        n = re.escape(nxt)
        a = re.search(rf"\b{n}\s*\+=\s*([^;]+);", block) or re.search(
            rf"\b{n}\s*=\s*[\w()\s]+?\+\s*([^;]+);", block
        )
        if a:
            p = _wt_int(code, a.group(1))
            if p:
                best = max(best, float(p))
    return best


def _wt_timeouts(code: str, funcs) -> list[int | None]:
    """Every watchdog channel timeout (ms) the code installs."""
    exprs: list[tuple[str, int]] = []
    for m in re.finditer(r"\bwindow\s*\.\s*max\s*=\s*([^,;}\n]+)", code):
        exprs.append((m.group(1).strip(), m.start()))
    for m in re.finditer(r"\.\s*window\s*=\s*(?:\(\s*struct\s+\w+\s*\)\s*)?\{", code):
        brace = m.end() - 1
        inner = code[brace + 1:_wt_close(code, brace)]
        mm = re.search(r"\.\s*max\s*=\s*([^,}\n]+)", inner)
        if mm:
            exprs.append((mm.group(1).strip(), m.start()))
        elif not re.search(r"\.\s*\w+\s*=", inner):
            parts = _wt_split_args(inner)
            if len(parts) >= 2:
                exprs.append((parts[1], m.start()))
    for pos, args in _wt_calls(code, "task_wdt_add"):
        if args:
            exprs.append((args[0], pos))
    values: list[int | None] = []
    for expr, pos in exprs:
        func = next((f for f in funcs if f[2] < pos < f[3]), None)
        if func and re.fullmatch(r"[A-Za-z_]\w*", expr) and expr in func[1]:
            k = func[1].index(expr)
            for _p, args in _wt_calls(code, func[0]):
                values.append(_wt_int(code, args[k]) if k < len(args) else None)
            continue
        values.append(_wt_int(code, expr))
    return values


def _wt_feed_calls(code: str, api: str):
    """(loops, [(loop, offset, callee, args)]) for every looped call reaching api.

    None when a timer/work/IRQ callback reaches the feed (its period is not
    modelled here). ``code`` must already be blanked.
    """
    funcs = _wt_functions(code)
    reach = {api}
    for _ in range(3):
        for name, _params, start, end in funcs:
            if name != "main" and any(re.search(rf"\b{re.escape(r)}\s*\(", code[start:end]) for r in reach):
                reach.add(name)
    for m in re.finditer(rf"\b(?:{_WT_CALLBACK_APIS})\s*\(", code):
        args = code[m.end():_wt_close(code, m.end() - 1)]
        if any(re.search(rf"\b{re.escape(r)}\b", args) for r in reach):
            return None
    loops = _wt_loops(code)
    calls = []
    for name in reach:
        for pos, args in _wt_calls(code, name):
            loop = _wt_innermost_loop(loops, pos)
            if loop is not None:
                calls.append((loop, pos, name, args))
    return loops, calls


def wdt_feed_sites(generated_code: str, api: str = "wdt_feed", chan_arg: int = 1):
    """(period lower bound ms, channel expr or None) per looped feed site.

    None when a callback reaches the feed (see _wt_feed_calls).
    """
    code = _wt_blank(generated_code)
    found = _wt_feed_calls(code, api)
    if found is None:
        return None
    loops, calls = found
    sites = []
    for loop, pos, name, args in calls:
        floor = _wt_loop_floor(code, loop, loops)
        lb = floor
        for cond, block in _wt_guards(code, loop, pos):
            lb = max(lb, _wt_guard_period(code, loop, loops, cond, block, floor))
        chan = None
        if name == api and len(args) > chan_arg:
            chan = re.sub(r"\s+", "", args[chan_arg])
        sites.append((lb, chan))
    return sites


def wdt_timing_relation(generated_code: str, api: str = "wdt_feed", chan_arg: int = 1) -> tuple[bool, str]:
    """Is every channel fed faster than its timeout? (False only when provably not.)"""
    code = _wt_blank(generated_code)
    timeouts = _wt_timeouts(code, _wt_functions(code))
    known = [t for t in timeouts if t is not None and t > 0]
    sites = wdt_feed_sites(generated_code, api, chan_arg)
    if sites is None:
        return True, "feed driven by a callback; period not modelled"
    if not sites or not known:
        return True, f"not determinable (feed sites {sites}, timeouts {timeouts})"
    fastest = min(lb for lb, _c in sites)
    if fastest >= min(known):
        return False, (
            f"every looped feed waits >= {fastest:g} ms between feeds, "
            f"but the shortest timeout is {min(known)} ms"
        )
    chans = [c for _lb, c in sites]
    if (
        len(known) == len(timeouts) >= 2
        and None not in chans
        and len(set(chans)) == len(chans) == len(timeouts)
        and not any("[" in c for c in chans)
    ):
        pairs = list(zip(sorted(lb for lb, _c in sites), sorted(known)))
        bad = [(lb, t) for lb, t in pairs if lb >= t]
        if bad:
            return False, (
                f"channels fed every >= {[lb for lb, _ in pairs]} ms cannot all beat "
                f"timeouts {sorted(known)} ms"
            )
    return True, f"feed period floors {sorted(lb for lb, _ in sites)} ms < timeouts {sorted(known)} ms"



def _flags_start_clear(generated_code: str, flags: set[str]) -> tuple[bool, str]:
    """No health flag has a non-zero file-scope initialiser."""
    code = _wt_blank(generated_code)
    outside = code
    for _name, _params, start, end in _wt_functions(code):
        outside = outside[:start] + " " * (end - start) + outside[end:]
    for flag in sorted(flags):
        m = re.search(rf"\b{re.escape(flag)}\s*=\s*([^;]+);", outside)
        if not m:
            continue
        expr = m.group(1).strip()
        inner = re.fullmatch(r"ATOMIC_INIT\s*\((.*)\)", expr, re.DOTALL)
        value = _wt_int(code, inner.group(1) if inner else expr)
        if value not in (None, 0):
            return False, f"{flag} initialised to {expr}"
    return True, "flag starts at 0"


def _worker_faster_than_check(generated_code: str, flags: set[str]) -> tuple[bool, str]:
    """Worker set-loop floor below the monitor loop's total sleep.

    Fails only when every loop that sets a health flag sleeps longer per
    iteration than the longest monitor (feeding) loop can.
    """
    code = _wt_blank(generated_code)
    found = _wt_feed_calls(code, "wdt_feed")
    if not found or not flags:
        return True, "not determinable"
    loops, calls = found
    helpers = {
        name for name, _p, start, end in _wt_functions(code)
        if re.search(r"\b(?:k_msleep|k_sleep|k_usleep|k_busy_wait)\s*\(|\bK_(?:MSEC|SECONDS|USEC|FOREVER)\b",
                     code[start:end])
    }
    monitor = {id(loop): loop for loop, _pos, _name, _args in calls}
    ceilings = [_wt_loop_ceiling(code, loop, loops, helpers) for loop in monitor.values()]
    if not ceilings or None in ceilings:
        return True, "monitor period not determinable"
    alt = "|".join(re.escape(f) for f in sorted(flags))
    setter = (
        rf"(?<![=!<>])\b(?:{alt})\s*=\s*(?!(?:0|false)\s*;)[^;=]+;"
        rf"|\batomic_(?:set|or)\s*\(\s*&\s*(?:{alt})\s*,\s*(?!(?:0|false)\s*\))"
        rf"|\batomic_(?:inc|set_bit)\s*\(\s*&\s*(?:{alt})\b"
    )
    floors = []
    for m in re.finditer(setter, code):
        loop = _wt_innermost_loop(loops, m.start())
        if loop is not None and id(loop) not in monitor:
            floors.append(_wt_loop_floor(code, loop, loops))
    if not floors:
        return True, "worker period not determinable"
    if min(floors) > max(ceilings):
        return False, (
            f"worker sets the flag every >= {min(floors):g} ms but main checks "
            f"every {max(ceilings):g} ms, so a healthy worker reads as stalled"
        )
    return True, f"worker floor {min(floors):g} ms <= check period {max(ceilings):g} ms"


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate watchdog thread health monitoring behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: install_timeout before setup (correct ordering)
    install_pos = find_in_code(generated_code, "wdt_install_timeout")
    setup_pos = find_in_code(generated_code, "wdt_setup")
    order_ok = install_pos != -1 and setup_pos != -1 and install_pos < setup_pos
    details.append(
        CheckDetail(
            check_name="install_before_setup",
            passed=order_ok,
            expected="wdt_install_timeout() called before wdt_setup()",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: (removed — superseded by more robust Check 7: health_flag_not_plain_int)

    # Check 3: wdt_feed is conditional on health flag (not unconditional)
    # AI failure: always calling wdt_feed regardless of worker state.
    # Some repeated feed path (followed through helpers such as a
    # feed_wdt() defined above main) must require a health flag to be set.
    # A whole-file "if (...alive...) ... wdt_feed" regex failed a feed in a
    # helper defined before the loop that tests the flag.
    blanked = _fg_blank(generated_code)
    paths = feed_paths(generated_code, _health_flags(generated_code))
    guard_flags = set().union(*paths) if paths else set()
    feed_is_conditional = any(paths)
    details.append(
        CheckDetail(
            check_name="wdt_feed_is_conditional",
            passed=feed_is_conditional,
            expected="wdt_feed() only called when worker health flag is set",
            actual="conditional" if feed_is_conditional else "unconditional - defeats purpose",
            check_type="constraint",
        )
    )

    # Check 3b: every feed the monitor loop can reach requires the health
    # flag to be set (requirement 5: flag 0 -> do NOT feed). Catches an
    # extra unconditional feed, an inverted test and a feeding else-branch.
    guarded = bool(paths) and all(paths)
    details.append(
        CheckDetail(
            check_name="feed_only_when_worker_alive",
            passed=guarded,
            expected="each repeated wdt_feed() runs only when the worker's alive flag is set",
            actual=(
                "all feeds guarded by the alive flag"
                if guarded
                else f"{sum(1 for p in paths if not p)} of {len(paths)} feed path(s) not guarded"
                if paths
                else "no feed in the monitor loop"
            ),
            check_type="constraint",
        )
    )

    # Check 3c: the timeout resets the SoC (requirement 2)
    code_only = _fg_blank(generated_code)
    resets = bool(re.search(r"\bWDT_FLAG_RESET_SOC\b", code_only)) and not re.search(
        r"\bWDT_FLAG_RESET_NONE\b", code_only
    )
    details.append(
        CheckDetail(
            check_name="timeout_resets_soc",
            passed=resets,
            expected="timeout installed with WDT_FLAG_RESET_SOC, never WDT_FLAG_RESET_NONE",
            actual="resets SoC" if resets else "no SoC reset on timeout",
            check_type="constraint",
        )
    )

    # Check 4: Worker flag reset after checking (prevents stale value)
    # AI failure: checking flag but never resetting it (always appears alive)
    # The flag that guards the feed is reset to 0 inside a function: a plain
    # store, atomic_set(&f, 0), atomic_clear(&f) or atomic_cas(&f, 1, 0).
    # A file-scope "= 0" initialiser does not count.
    candidates = guard_flags or {
        f for f in _health_flags(generated_code) if re.search(r"alive|health|flag", f)
    }
    flag_reset = any(_flag_cleared(blanked, f) for f in candidates)
    details.append(
        CheckDetail(
            check_name="flag_reset_after_check",
            passed=flag_reset,
            expected="Health flag reset to 0 after checking (so worker must set again)",
            actual="reset" if flag_reset else "not reset - worker always appears alive",
            check_type="constraint",
        )
    )

    # Check 5: Worker thread sets flag in a loop (periodically signals liveness)
    # The guarding flag is set non-zero (store, atomic_set/atomic_inc) inside
    # a loop body, directly or through a helper the loop calls.
    has_flag_set_in_loop = any(_flag_set_in_loop(blanked, f) for f in candidates)
    details.append(
        CheckDetail(
            check_name="worker_sets_flag_in_loop",
            passed=has_flag_set_in_loop,
            expected="Worker thread sets health flag to 1 inside a loop",
            actual="present" if has_flag_set_in_loop else "missing",
            check_type="constraint",
        )
    )

    # Check 6: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() check before WDT operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 7: Health/alive flag must NOT be a plain int without volatile/atomic
    # LLM failure: `static int health = 0` allows compiler to cache the value across threads
    # Simplified: check if volatile or atomic_t appears on the flag declaration line
    flag_patterns = [
        r'volatile\s+\w+\s+\w*(?:health|alive|running|ok)\w*',
        r'atomic_t\s+\w*(?:health|alive|running|ok)\w*',
    ]
    has_safe_qualifier = any(re.search(p, generated_code) for p in flag_patterns)
    # Also accept atomic_set / atomic_get usage on the flag
    flag_var_match = re.search(
        r"\b(\w*(?:health|alive|flag|running)\w*)\s*[=;]", generated_code
    )
    flag_is_safe = has_safe_qualifier
    if not flag_is_safe and flag_var_match:
        flag_name = flag_var_match.group(1)
        # Accept atomic_set / atomic_get usage
        has_atomic_ops = bool(
            re.search(rf"atomic_(?:set|get|cas)\s*\(\s*&?\s*{re.escape(flag_name)}", generated_code)
        )
        # Check if volatile appears on the same line as the flag declaration
        decl_line_match = re.search(
            rf"volatile[^\n]*{re.escape(flag_name)}|{re.escape(flag_name)}[^\n]*volatile",
            generated_code,
        )
        flag_is_safe = has_atomic_ops or (decl_line_match is not None)
    details.append(
        CheckDetail(
            check_name="health_flag_not_plain_int",
            passed=flag_is_safe,
            expected="Health/alive flag declared volatile or atomic_t (not plain int)",
            actual="safe (volatile/atomic)" if flag_is_safe else "plain int - compiler may cache value",
            check_type="constraint",
        )
    )

    # Check 8: the monitor feeds more often than the watchdog times out.
    # Compared as resolved values (#defines, consts, K_MSEC/K_SECONDS,
    # k_msleep): the sleep of the loop that reaches wdt_feed() against
    # window.max. (This used to read the first k_sleep in the file, which is
    # the worker's 500 ms sleep, and passed a 5 s monitor loop.)
    timing_ok, timing_why = wdt_timing_relation(generated_code)
    details.append(
        CheckDetail(
            check_name="feed_interval_less_than_wdt_timeout",
            passed=timing_ok,
            expected="Monitor loop feeds more often than the WDT timeout (window.max)",
            actual=timing_why,
            check_type="constraint",
        )
    )

    # Check 9: the health flag starts at 0 (requirement 1). A flag that
    # starts set lets the first check feed without any proof of life.
    init_ok, init_why = _flags_start_clear(generated_code, candidates)
    details.append(
        CheckDetail(
            check_name="health_flag_initially_zero",
            passed=init_ok,
            expected="health flag declared without initialiser or initialised to 0",
            actual=init_why,
            check_type="constraint",
        )
    )

    # Check 10: the worker refreshes the flag more often than main checks it
    # (500 ms vs 1 s in the prompt). A worker slower than the check period
    # leaves the flag clear at some checks, so a healthy worker is reported
    # stalled and feeds are skipped.
    rate_ok, rate_why = _worker_faster_than_check(generated_code, candidates)
    details.append(
        CheckDetail(
            check_name="worker_updates_faster_than_check",
            passed=rate_ok,
            expected="worker loop period not longer than main check period",
            actual=rate_why,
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
