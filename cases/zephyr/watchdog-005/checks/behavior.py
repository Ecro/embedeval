"""Behavioral checks for watchdog with thread health monitoring application."""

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

    # Check 8: Feed loop interval must be less than WDT timeout to ensure timely feeding
    # LLM failure: sleep interval >= wdt timeout means watchdog fires before being fed
    wdt_timeout_match = re.search(
        r"\.window\s*\.\s*max\s*=\s*(\d+)|window\.max\s*=\s*(\d+)",
        generated_code,
    )
    feed_interval_match = re.search(
        r"k_sleep\s*\(\s*K_MSEC\s*\(\s*(\d+)\s*\)\s*\)|"
        r"k_sleep\s*\(\s*K_SECONDS\s*\(\s*(\d+)\s*\)\s*\)",
        generated_code,
    )
    timing_margin_ok = True  # default pass if values cannot be extracted
    if wdt_timeout_match and feed_interval_match:
        wdt_ms = int(wdt_timeout_match.group(1) or wdt_timeout_match.group(2))
        if feed_interval_match.group(1):
            feed_ms = int(feed_interval_match.group(1))
        else:
            feed_ms = int(feed_interval_match.group(2)) * 1000
        timing_margin_ok = feed_ms < wdt_ms
    details.append(
        CheckDetail(
            check_name="feed_interval_less_than_wdt_timeout",
            passed=timing_margin_ok,
            expected="Feed loop sleep interval < WDT timeout (must feed before timeout fires)",
            actual=(
                f"feed={feed_ms}ms < wdt={wdt_ms}ms: ok"
                if (wdt_timeout_match and feed_interval_match and timing_margin_ok)
                else (
                    f"feed={feed_ms}ms >= wdt={wdt_ms}ms: TOO SLOW"
                    if (wdt_timeout_match and feed_interval_match)
                    else "could not extract timing values"
                )
            ),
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
