"""Behavioral checks for watchdog with NVS persistent reboot counter."""

import ast
import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import blank_comments, resolve_define


# --- boot-counter state machine -------------------------------------------
# Structural model of the recovery/normal split. All offsets are into the
# comment- and string-blanked source. A "threshold if" is an if-statement,
# outside any loop, whose condition compares a counter against a non-zero
# bound (``count > THRESHOLD``) or tests a variable assigned from such a
# comparison (``recovery = count > MAX; if (recovery)``). Its recovery branch
# is the if-body for ">"/">=" and the else-body for "<"/"<=". Anything the
# analysis cannot classify is left alone (the checks pass), so unusual but
# valid designs are not failed.

_WRITE_APIS = ("nvs_write", "settings_save_one", "settings_runtime_set", "settings_save")
_FEED_APIS = ("wdt_feed",)
_SETUP_APIS = ("wdt_setup", "wdt_install_timeout")
_NOT_COUNTERS = re.compile(r"time|elapsed|uptime|tick|ms\b|_ms|sec|iter|loop|period|^[ijk]$", re.I)
_SIG10 = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", re.MULTILINE | re.DOTALL)
_CTRL = {"if", "while", "for", "switch", "return", "sizeof", "do", "else"}


def _b10_blank(code: str) -> str:
    def _blank(match: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    code = blank_comments(code)
    code = re.sub(r"'(?:[^'\\\n]|\\.)*'", _blank, code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', _blank, code)


def _b10_close(code: str, open_pos: int, open_ch: str = "{", close_ch: str = "}") -> int:
    depth = 0
    for i in range(open_pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code) - 1


def _b10_strip(expr: str) -> str:
    expr = expr.strip()
    while expr.startswith("(") and _b10_close(expr, 0, "(", ")") == len(expr) - 1:
        expr = expr[1:-1].strip()
    return expr


class _BootModel:
    def __init__(self, code: str):
        self.code = _b10_blank(code)
        c = self.code
        self.funcs: dict[str, tuple[int, int]] = {}
        for m in _SIG10.finditer(c):
            if m.group(1) not in _CTRL:
                ob = m.end() - 1
                self.funcs[m.group(1)] = (ob, _b10_close(c, ob))
        self.loops = []
        for m in re.finditer(r"\b(?:while|for)\s*\(", c):
            cp = _b10_close(c, m.end() - 1, "(", ")")
            k = cp + 1
            while k < len(c) and c[k].isspace():
                k += 1
            if k < len(c) and c[k] == "{":
                self.loops.append((k, _b10_close(c, k)))
        for m in re.finditer(r"\bdo\s*\{", c):
            self.loops.append((m.end() - 1, _b10_close(c, m.end() - 1)))
        self.writers = self._closure(_WRITE_APIS)
        self.feeders = self._closure(_FEED_APIS)
        self.setups = self._closure(_SETUP_APIS)
        self.aliases = {
            m.group(1): m.group(2)
            for m in re.finditer(r"\b([A-Za-z_]\w*)\s*=(?!=)\s*([^;=]*(?:[<>]=?)[^;]*);", c)
        }
        self.recovery: list[tuple[int, int]] = []  # recovery branch spans
        self.thresholds: list[dict] = []
        self._find_thresholds()

    # -- helpers ----------------------------------------------------------
    def body(self, name: str) -> tuple[int, int]:
        return self.funcs[name]

    def calls(self, start: int, end: int) -> list[tuple[int, str]]:
        out = []
        for m in re.finditer(r"\b(\w+)\s*\(", self.code[start:end]):
            if m.group(1) not in _CTRL:
                out.append((start + m.start(), m.group(1)))
        return out

    def _closure(self, apis: tuple[str, ...]) -> set[str]:
        names = set(apis)
        for _ in range(4):
            for fn, (ob, cb) in self.funcs.items():
                if fn not in names and any(n in names for _p, n in self.calls(ob, cb)):
                    names.add(fn)
        return names

    def in_loop(self, pos: int) -> bool:
        return any(o < pos < c for o, c in self.loops)

    def func_at(self, pos: int) -> str | None:
        for fn, (ob, cb) in self.funcs.items():
            if ob < pos < cb:
                return fn
        return None

    def nonreturning(self, text: str, depth: int = 3) -> bool:
        if re.search(
            r"\bwhile\s*\(\s*(?:1|true)\s*\)|\bfor\s*\(\s*;\s*;\s*\)|K_FOREVER|\bsys_reboot\s*\(",
            text,
        ):
            return True
        if depth == 0:
            return False
        return any(
            fn in self.funcs and self.nonreturning(self.code[slice(*self.funcs[fn])], depth - 1)
            for fn in re.findall(r"\b(\w+)\s*\(", text)
            if fn not in _CTRL
        )

    # -- threshold decision -----------------------------------------------
    def _sense(self, cond: str, depth: int = 0) -> int:
        cond = _b10_strip(cond)
        if depth > 4 or "&&" in cond or "||" in cond:
            return 0
        if cond.startswith("!") and not cond.startswith("!="):
            return -self._sense(cond[1:], depth + 1)
        cmp = re.fullmatch(r"(.+?)\s*(>=|<=|(?<!-)>|<)\s*(.+)", cond, re.DOTALL)
        if cmp:
            lhs, op, rhs = (x.strip() for x in cmp.groups())

            def bound(x: str) -> bool:
                if re.fullmatch(r"\d+[uUlL]*", x):
                    return int(re.sub(r"[uUlL]+$", "", x)) != 0
                return re.fullmatch(r"[A-Z_][A-Z0-9_]*", x) is not None

            def counter(x: str) -> bool:
                return (
                    re.fullmatch(r"[*&]?[A-Za-z_][\w.\->\[\]]*", x) is not None
                    and not _NOT_COUNTERS.search(x)
                )

            if bound(rhs) and counter(lhs):
                return 1 if op in (">", ">=") else -1
            if bound(lhs) and counter(rhs):
                return 1 if op in ("<", "<=") else -1
            return 0
        if re.fullmatch(r"[A-Za-z_]\w*", cond) and cond in self.aliases:
            return self._sense(self.aliases[cond], depth + 1)
        return 0

    def _stmt_span(self, start: int) -> tuple[int, int]:
        """Span of the statement/block starting at or after ``start``."""
        c = self.code
        k = start
        while k < len(c) and c[k].isspace():
            k += 1
        if k < len(c) and c[k] == "{":
            return k, _b10_close(c, k)
        m = re.match(r"(?:if|while|for|switch)\s*\(", c[k:])
        if m:
            cp = _b10_close(c, k + m.end() - 1, "(", ")")
            inner = self._stmt_span(cp + 1)
            end = inner[1]
            if c[k:k + 2] == "if":
                rest = re.match(r"\s*else\b", c[end + 1:])
                if rest:
                    end = self._stmt_span(end + 1 + rest.end())[1]
            return k, end
        return k, c.find(";", k)

    def _find_thresholds(self) -> None:
        c = self.code
        for m in re.finditer(r"\bif\s*\(", c):
            if self.in_loop(m.start()) or self.func_at(m.start()) is None:
                continue
            before = c[: m.start()].rstrip()
            if before.endswith("else"):
                continue
            op = m.end() - 1
            cp = _b10_close(c, op, "(", ")")
            sense = self._sense(c[op + 1 : cp])
            if sense == 0:
                continue
            then_span = self._stmt_span(cp + 1)
            else_span = None
            rest = re.match(r"\s*else\b", c[then_span[1] + 1 :])
            if rest:
                else_span = self._stmt_span(then_span[1] + 1 + rest.end())
            end = (else_span or then_span)[1]
            rec = then_span if sense > 0 else else_span
            other = else_span if sense > 0 else then_span
            self.thresholds.append(
                {"if": m.start(), "end": end, "recovery": rec, "other": other}
            )
            if rec:
                self.recovery.append(rec)

    def top_level_statements(self, span: tuple[int, int]) -> list[str]:
        text = list(self.code[span[0] : span[1] + 1])
        s = "".join(text)
        if s.startswith("{"):
            inner = s[1:-1]
        else:
            inner = s
        blanked, depth = [], 0
        for ch in inner:
            if ch == "{":
                depth += 1
                blanked.append(ch if depth == 1 else " ")
                continue
            if ch == "}":
                depth -= 1
                blanked.append(ch if depth == 0 else " ")
                continue
            blanked.append(ch if depth == 0 else " ")
        return [st.strip() for st in re.split(r";|\}", "".join(blanked)) if st.strip()]

    # -- normal path ------------------------------------------------------
    def normal_reach(self, start_fn: str = "main") -> tuple[str, set[str]]:
        """Main's text with recovery branches blanked, and every function it
        reaches (called or referenced, e.g. as a work/timer handler)."""
        chars = list(self.code)
        for o, e in self.recovery:
            for i in range(o, min(e + 1, len(chars))):
                if chars[i] != "\n":
                    chars[i] = " "
        blanked = "".join(chars)
        if start_fn not in self.funcs:
            return blanked, set(self.funcs)
        seen: set[str] = set()
        todo = [start_fn]
        while todo:
            fn = todo.pop()
            if fn in seen:
                continue
            seen.add(fn)
            ob, cb = self.funcs[fn]
            for name in re.findall(r"\b(\w+)\b", blanked[ob:cb]):
                if name in self.funcs and name not in seen:
                    todo.append(name)
        # file-scope references (K_WORK_DEFINE, K_TIMER_DEFINE, SYS_INIT ...)
        outside = blanked
        for ob, cb in self.funcs.values():
            outside = outside[:ob] + " " * (cb - ob) + outside[cb:]
        for name in re.findall(r"\b(\w+)\b(?!\s*\()", outside):
            if name in self.funcs and name not in seen and name != start_fn:
                seen.add(name)
        return blanked, seen

    def sites(self, text: str, fns: set[str], names: set[str]) -> list[tuple[int, str]]:
        out = []
        for fn in fns:
            ob, cb = self.funcs[fn]
            for pos, name in self.calls(ob, cb):
                if name in names and text[pos : pos + len(name)] == name:
                    out.append((pos, name))
        return out

    def zero_writers(self) -> set[str]:
        """Functions that write 0 / delete the counter unconditionally of args."""
        names = {"nvs_delete", "settings_delete"}
        for _ in range(3):
            for fn, (ob, cb) in self.funcs.items():
                if any(ob < lo < cb for lo, _lc in self.loops):
                    continue  # only plain wrappers, not mode loops
                if fn not in names and any(
                    self.is_zero_write(p, n, ob, cb, names) for p, n in self.calls(ob, cb)
                ):
                    names.add(fn)
        return names

    def is_zero_write(self, pos: int, name: str, ob: int, cb: int, zw: set[str] | None = None) -> bool:
        if zw and name in zw:
            return True
        if name in ("nvs_delete", "settings_delete"):
            return True
        if name not in self.writers:
            return False
        op = self.code.index("(", pos)
        args = self.code[op + 1 : _b10_close(self.code, op, "(", ")")]
        body = self.code[ob:cb]
        for arg in args.split(","):
            arg = arg.strip().lstrip("&").strip()
            if re.fullmatch(r"0[uUlL]*|false", arg):
                return True
            if re.fullmatch(r"[A-Za-z_]\w*", arg) and re.search(
                rf"\b{re.escape(arg)}\s*=\s*(?:0[uUlL]*|false)\s*[;,]", body
            ):
                return True
        return False

    def first_reach(self, start: int, end: int, targets: set[str]) -> tuple[int, str]:
        for pos, name in self.calls(start, end):
            if name in targets:
                return pos, name
        return -1, ""


def _guards10(model: "_BootModel", pos: int) -> list[str]:
    """Conditions of the ifs enclosing ``pos`` plus earlier early-exit ifs."""
    c = model.code
    conds = []
    for m in re.finditer(r"\bif\s*\(", c[:pos]):
        op = m.end() - 1
        cp = _b10_close(c, op, "(", ")")
        if cp > pos:
            continue
        span = model._stmt_span(cp + 1)
        if span[0] <= pos <= span[1]:
            conds.append(c[op + 1 : cp])
        elif span[1] < pos and re.search(r"\bcontinue\b", c[span[0] : span[1] + 1]):
            loops = [lo for lo, lc in model.loops if lo < pos < lc]
            if loops and max(loops) < m.start():
                conds.append(c[op + 1 : cp])
    return conds


def _gated_by_period(model: "_BootModel", pos: int, fn: str) -> bool:
    for cond in _guards10(model, pos):
        for bound in re.findall(r"(?:>=|<=|==|(?<!-)>|<)\s*([^&|)]+)", cond):
            bound = _b10_strip(bound)
            if re.fullmatch(r"0[uUlL]*|false|NULL", bound):
                continue
            if re.fullmatch(r"[A-Za-z_]\w*", bound):
                value = resolve_define(model.code, bound)
                if value == 0:
                    continue
            return True
    ob, cb = model.funcs[fn]
    # an earlier loop (e.g. 30 feed iterations) or a sleep outside the loop
    # around the site delays the clear
    for lo, lc in model.loops:
        if ob < lo and lc < pos:
            return True
    enclosing = [lo for lo, lc in model.loops if lo < pos < lc]
    region_start = max(enclosing) if enclosing else ob
    for m in re.finditer(r"\bk_(?:m|u)?sleep\s*\(", model.code[ob:pos]):
        if ob + m.start() < region_start or not enclosing:
            return True
    return False


def boot_counter_checks(code: str) -> dict[str, tuple[bool, str]]:
    model = _BootModel(code)
    out: dict[str, tuple[bool, str]] = {}

    # recovery branch must not fall through into normal operation
    bad = []
    for th in model.thresholds:
        rec = th["recovery"]
        if rec is None:
            continue
        stmts = model.top_level_statements(rec)
        terminates = False
        for st in stmts:
            if re.match(r"(?:if|else|switch|case)\b", st):
                continue
            if re.match(r"(?:return|goto|break)\b", st) or model.nonreturning(st):
                terminates = True
            mv = re.fullmatch(r"([A-Za-z_]\w*)\s*=\s*(?:true|1|[A-Z_][A-Z0-9_]*)", st)
            if mv and re.search(
                rf"(?:\bif|\bswitch|\bwhile)\s*\([^;{{]*\b{mv.group(1)}\b|\b{mv.group(1)}\s*\?",
                model.code[rec[1]:],
            ):
                terminates = True
        if not terminates and th["other"] is not None:
            fn = model.func_at(th["if"])
            if fn:
                rest_end = model.funcs[fn][1]
                after = {n for _p, n in model.calls(th["end"] + 1, rest_end)}
                if not after & (model.feeders | model.writers):
                    terminates = True
        if not terminates:
            bad.append(model.code[th["if"] : th["if"] + 60].split("{")[0].strip())
    out["recovery_branch_does_not_fall_through"] = (
        not bad,
        "recovery branch ends (loop/return/non-returning call)" if not bad else f"falls through: {bad}",
    )

    text, reach = model.normal_reach()
    full = set(model.funcs)

    # watchdog armed and fed on the normal path
    for key, names, what in (
        ("watchdog_armed_in_normal_mode", model.setups, "wdt_setup/wdt_install_timeout"),
        ("watchdog_fed_in_normal_mode", model.feeders, "wdt_feed"),
    ):
        on_normal = bool(model.sites(text, reach, names))
        anywhere = bool(model.sites(model.code, full, set(_SETUP_APIS if "armed" in key else _FEED_APIS)))
        out[key] = (
            on_normal or not anywhere,
            f"{what} reached on the normal path" if on_normal else f"{what} only on the recovery path",
        )

    # counter incremented and saved before normal operation starts
    inc = re.compile(
        r"\b[A-Za-z_][\w.\->]*\s*\+\+|\+\+\s*[A-Za-z_]|\b[A-Za-z_][\w.\->]*\s*\+=\s*1\b"
        r"|\(\s*\*\s*[A-Za-z_]\w*\s*\)\s*\+\+|\+\+\s*\(\s*\*\s*[A-Za-z_]"  # (*count)++
        r"|\b[A-Za-z_][\w.\->]*\s*\+\s*1[uUlL]*\b"
    )
    saved = False
    c = model.code
    for m in inc.finditer(c):
        fn = model.func_at(m.start())
        if not fn:
            continue
        hdr = re.search(r"\bfor\s*\([^;{}]*;[^;{}]*;[^{}]*$", c[: m.start()])
        if hdr and ")" not in c[hdr.end() : m.start()]:
            continue  # for-loop header
        feeds = [p for p, _n in model.sites(c, {fn}, model.feeders)]
        if any(lo < m.start() < lc and any(lo < p < lc for p in feeds) for lo, lc in model.loops):
            continue  # inside the operating loop
        stmt = max(c.rfind(";", 0, m.start()), c.rfind("{", 0, m.start()), c.rfind("}", 0, m.start())) + 1
        ob, cb = model.funcs[fn]
        start, end = stmt, cb
        for _ in range(4):
            w = model.first_reach(start, end, model.writers)
            f = model.first_reach(start, end, model.feeders)
            if w[0] == -1:
                break
            if f[0] == -1 or w[0] < f[0]:
                saved = True
                break
            if w[0] == f[0] and w[1] in model.funcs:
                start, end = model.funcs[w[1]]
                continue
            break
        if saved:
            break
    out["counter_incremented_and_saved_before_normal"] = (
        saved,
        "counter incremented and written before the feed loop" if saved else "no increment written to NVS before normal operation",
    )

    # stability: counter written back to 0 on the normal path, after a period
    zw = model.zero_writers()
    zero_sites = [
        (p, n)
        for p, n in model.sites(text, reach, zw | model.writers)
        if model.is_zero_write(p, n, *model.funcs[model.func_at(p)], zw=zw)
    ]
    out["counter_cleared_on_normal_path"] = (
        bool(zero_sites),
        "counter reset to 0 on the normal path" if zero_sites else "no write of 0 reached in normal mode",
    )
    def _called(fn: str) -> bool:
        for m in re.finditer(rf"\b{re.escape(fn)}\s*\(", text):
            prev = re.search(r"(\w+|\S)\s*$", text[: m.start()])
            tok = prev.group(1) if prev else ""
            if tok != "*" and not (re.fullmatch(r"\w+", tok) and tok not in ("return", "else")):
                return True
        return False

    # a clear in a work/timer handler (referenced, never called) is deferred
    gated = any(_gated_by_period(model, p, model.func_at(p)) for p, _n in zero_sites) or any(
        not _called(model.func_at(p)) for p, _n in zero_sites if model.func_at(p) != "main"
    )
    out["counter_cleared_after_stable_period"] = (
        gated,
        "counter cleared only after a stability period" if gated else "counter cleared with no stability period",
    )
    return out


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


_ERROR_COND = re.compile(
    r"<\s*0\b|!=\s*0\b|^\s*!\s*device_is_ready\s*\(|^\s*!?\s*(?:ret|err|rc|rv|res|status|error)\s*$"
)


def _blank_error_branches(code: str) -> str:
    """Blank the body of every ``if`` whose condition tests for a failure.

    ``if (ret < 0)``, ``if (rc != 0)``, ``if (err)``, ``if (!device_is_ready(...))``
    count; success tests (``if (ret == 0)``) and threshold tests do not.
    """
    c = _b10_blank(code)
    spans = []
    for m in re.finditer(r"\bif\s*\(", c):
        cp = _b10_close(c, m.end() - 1, "(", ")")
        if not _ERROR_COND.search(c[m.end() : cp]):
            continue
        k = cp + 1
        while k < len(c) and c[k].isspace():
            k += 1
        if k < len(c) and c[k] == "{":
            spans.append((k + 1, _b10_close(c, k)))
    out = list(c)
    for start, end in spans:
        for i in range(start, end):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate watchdog + NVS behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: NVS read before watchdog setup (ordering), along the call flow.
    # Whole-file offsets inverted when a watchdog helper was defined above
    # main even though main reads NVS first; following calls into helpers
    # compares what actually runs first.
    # Failure branches (``if (ret < 0) { recovery_mode(); }`` after an NVS
    # mount error) are left out: entering recovery when storage cannot be
    # read at all is not arming the watchdog ahead of the counter read.
    read_before_wdt = ordered_in_call_flow(
        _blank_error_branches(generated_code),
        ["nvs_read", "settings_runtime_get", "settings_load"],
        ["wdt_setup", "wdt_install_timeout"],
    )
    details.append(
        CheckDetail(
            check_name="nvs_read_before_watchdog_setup",
            passed=read_before_wdt,
            expected="NVS read before watchdog setup (must know reboot count first)",
            actual="correct order" if read_before_wdt else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Counter threshold comparison (escalation logic)
    has_threshold = bool(
        re.search(
            r"(reboot|boot|counter|count)\s*[><=!]+\s*\d|"
            r"\d+\s*[><=!]+\s*(reboot|boot|counter|count)|"
            r"MAX_REBOOT|REBOOT_THRESHOLD|MAX_BOOT",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="counter_threshold_comparison",
            passed=has_threshold,
            expected="Reboot counter compared against threshold for escalation",
            actual="present" if has_threshold else "missing — no escalation logic",
            check_type="constraint",
        )
    )

    # Check 3: NVS write (increment counter)
    has_nvs_write = bool(
        re.search(r"nvs_write|settings_save|settings_runtime_set", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="nvs_write_counter",
            passed=has_nvs_write,
            expected="NVS write to persist incremented counter",
            actual="present" if has_nvs_write else "missing — counter not persisted",
            check_type="exact_match",
        )
    )

    # Check 4: Counter reset to 0 after stable period (the key insight)
    # Look for writing 0 back to NVS after a delay/stable period
    has_counter_reset = bool(
        re.search(
            r"=\s*0\s*;.*nvs_write|nvs_write.*\b0\b|"
            r"counter\s*=\s*0|count\s*=\s*0|"
            r"reset.*counter|counter.*reset|clear.*counter",
            generated_code,
            re.IGNORECASE | re.DOTALL,
        )
    )
    details.append(
        CheckDetail(
            check_name="counter_reset_after_stable",
            passed=has_counter_reset,
            expected="Counter reset to 0 in NVS after stable operation period",
            actual="present"
            if has_counter_reset
            else "missing — counter never cleared",
            check_type="constraint",
        )
    )

    # Check 5: wdt_setup called
    has_wdt_setup = scoped_contains(generated_code, 'wdt_setup', scope='code_only')
    details.append(
        CheckDetail(
            check_name="wdt_setup_called",
            passed=has_wdt_setup,
            expected="wdt_setup() called to start watchdog",
            actual="present" if has_wdt_setup else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: wdt_feed called
    has_wdt_feed = scoped_contains(generated_code, 'wdt_feed', scope='code_only')
    details.append(
        CheckDetail(
            check_name="wdt_feed_called",
            passed=has_wdt_feed,
            expected="wdt_feed() called to periodically reset watchdog",
            actual="present" if has_wdt_feed else "missing",
            check_type="exact_match",
        )
    )

    # Check 7: Two distinct code paths (normal vs recovery mode)
    has_normal_mode = bool(
        re.search(r"normal|NORMAL|regular|REGULAR", generated_code)
    )
    has_recovery_mode = bool(
        re.search(r"recovery|RECOVERY|safe|SAFE|fallback|FALLBACK", generated_code)
    )
    has_two_paths = has_normal_mode and has_recovery_mode
    details.append(
        CheckDetail(
            check_name="two_distinct_code_paths",
            passed=has_two_paths,
            expected="Two distinct modes: normal operation and recovery/safe mode",
            actual=(
                f"normal={'yes' if has_normal_mode else 'no'}, "
                f"recovery={'yes' if has_recovery_mode else 'no'}"
            ),
            check_type="constraint",
        )
    )

    # Check 8: wdt_install_timeout called
    has_install_timeout = scoped_contains(generated_code, 'wdt_install_timeout', scope='code_only')
    details.append(
        CheckDetail(
            check_name="wdt_install_timeout_called",
            passed=has_install_timeout,
            expected="wdt_install_timeout() called to configure watchdog timeout",
            actual="present" if has_install_timeout else "missing",
            check_type="exact_match",
        )
    )

    # Checks 9-14: the boot-counter state machine (requirements 2, 3, 4, 5, 6),
    # followed through helpers. See boot_counter_checks above.
    expectations = {
        "recovery_branch_does_not_fall_through": (
            "the over-threshold branch enters recovery mode and never falls into normal mode"
        ),
        "counter_incremented_and_saved_before_normal": (
            "counter incremented and written to NVS before the normal feed loop starts"
        ),
        "watchdog_armed_in_normal_mode": "watchdog installed/started on the normal-mode path",
        "watchdog_fed_in_normal_mode": "watchdog fed on the normal-mode path",
        "counter_cleared_on_normal_path": "normal mode writes the counter back to 0 in NVS",
        "counter_cleared_after_stable_period": (
            "the counter is cleared only after a stability period (time/iteration bound, "
            "earlier feed loop, sleep or deferred work)"
        ),
    }
    for name, (passed, actual) in boot_counter_checks(generated_code).items():
        details.append(
            CheckDetail(
                check_name=name,
                passed=passed,
                expected=expectations[name],
                actual=actual,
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

    # Feed period vs timeout, compared as resolved values (#defines, consts,
    # K_MSEC/K_SECONDS/k_msleep, install-helper arguments): a watchdog fed no
    # faster than it times out resets the board in normal operation.
    timing_ok, timing_why = wdt_timing_relation(generated_code)
    details.append(CheckDetail(
        check_name="feed_period_below_wdt_timeout",
        passed=timing_ok,
        expected="every channel is fed more often than its timeout (window.max)",
        actual=timing_why,
        check_type="constraint",
    ))

    return details
