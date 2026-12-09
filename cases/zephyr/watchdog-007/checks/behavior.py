"""Behavioral checks for multi-thread watchdog monitoring application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import strip_comments, strip_string_literals
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow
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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate multi-thread WDT behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: every per-thread health flag is written by some thread.
    # A flag counts as reported when it is written directly
    # (atomic_set(&flag, ...)) or handed by address to anything other than a
    # read-only atomic op — a shared worker_body(id, &flag) helper or a
    # K_THREAD_DEFINE/k_thread_create argument — while the code writes
    # through an atomic_t pointer somewhere. Counting `atomic_set` tokens
    # demanded three copies of the same worker and failed the factored form,
    # and counted tokens inside printk strings.
    stripped_code = strip_string_literals(strip_comments(generated_code))
    write_ops = r"atomic_(?:set|inc|add|or|cas|set_bit)"
    read_only_ops = {"atomic_get", "atomic_clear", "atomic_test_bit", "atomic_ptr_get"}
    flags = set(re.findall(r"\batomic_t\s+(\w+)", stripped_code))
    # every non-pointer atomic_t, incl. "atomic_t a, b, c;" — one declaration
    # line for all three flags is as valid as three lines
    declared = set()
    for decl in re.findall(r"\batomic_t\s+([^;()]+);", stripped_code):
        decl = re.sub(r"=\s*(?:\{[^}]*\}|[^,]*)", "", decl)
        for item in decl.split(","):
            name = re.match(r"\s*(\w+)", item)
            if name:
                declared.add(name.group(1))
    flags |= {d for d in declared if not re.search(rf"\b{d}\s*\[", stripped_code)}
    writes_through_pointer = bool(
        re.search(rf"\b{write_ops}\s*\(\s*(?!&)\w+\s*[,)]", stripped_code)
    )
    reported: set[str] = set()
    for flag in flags:
        if re.search(rf"\b{write_ops}\s*\(\s*&\s*{flag}\b", stripped_code):
            reported.add(flag)
            continue
        if not writes_through_pointer:
            continue
        for ref in re.finditer(rf"&\s*{flag}\b", stripped_code):
            callee = re.search(r"(\w+)\s*\([^()]*$", stripped_code[: ref.start()])
            if callee and callee.group(1) not in read_only_ops:
                reported.add(flag)
                break
    # One array or bitmap of per-thread flags (atomic_t health[N],
    # ATOMIC_DEFINE(health, N)) indexed by worker id is the same design.
    flag_sets = set(re.findall(r"\batomic_t\s+(\w+)\s*\[", stripped_code)) | set(
        re.findall(r"\bATOMIC_DEFINE\s*\(\s*(\w+)", stripped_code)
    )
    flag_set_written = any(
        re.search(rf"\b{write_ops}\s*\(\s*&?\s*{name}\b", stripped_code)
        for name in flag_sets
    )
    all_threads_report = len(reported) >= 3 or flag_set_written
    details.append(
        CheckDetail(
            check_name="all_threads_set_flags",
            passed=all_threads_report,
            expected="at least 3 per-thread atomic flags written by worker threads",
            actual=f"flags written: {sorted(reported)}",
            check_type="constraint",
        )
    )

    # Check 2: wdt_feed called only after checking all flags (supervisor feeds)
    # Some function reaches a flag read/clear before it reaches wdt_feed(),
    # following helper calls. Whole-file offsets failed a feed()/all_healthy()
    # helper defined above the supervisor.
    feed_after_check = ordered_in_call_flow(
        generated_code,
        ["atomic_get", "atomic_clear", "atomic_cas", "atomic_test_bit",
         "atomic_test_and_clear_bit"],
        ["wdt_feed"],
    )
    details.append(
        CheckDetail(
            check_name="wdt_feed_after_flag_check",
            passed=feed_after_check,
            expected="wdt_feed called after checking/clearing health flags",
            actual="correct order" if feed_after_check else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2b: the supervisor feeds only when ALL per-thread flags are set
    # (5b/5c). Every repeated feed path must prove at least three distinct
    # flags set (or the flag array/bitmap), so "any flag" (||) and a feeding
    # else-branch fail.
    health = flags | declared | flag_sets
    paths = feed_paths(generated_code, health)
    all_required = bool(paths) and all(
        len(p) >= 3 or (p & flag_sets) for p in paths
    )
    details.append(
        CheckDetail(
            check_name="feed_requires_all_flags",
            passed=all_required,
            expected="each supervisor wdt_feed() runs only when all 3 health flags are set",
            actual=(
                f"flags proven set per feed path: {[sorted(p) for p in paths]}"
                if paths
                else "no feed in the supervisor loop"
            ),
            check_type="constraint",
        )
    )

    # Check 2c: every health flag is cleared after a successful check (5b),
    # so a thread that hangs later is not still counted healthy.
    clear_ops = (
        r"atomic_clear\s*\(\s*&?\s*(\w+)"
        r"|atomic_(?:set|and)\s*\(\s*&?\s*(\w+)[^,;]*,\s*(?:0|false)\s*\)"
        r"|atomic_cas\s*\(\s*&?\s*(\w+)[^,;]*,[^,;]+,\s*(?:0|false)\s*\)"
        r"|atomic_clear_bit\s*\(\s*&?\s*(\w+)"
    )
    cleared = {
        next(g for g in m.groups() if g)
        for m in re.finditer(clear_ops, stripped_code)
    }
    pointer_clear = bool(
        re.search(r"\batomic_(?:clear|set)\s*\(\s*(?!&)\w+\s*[,)]", stripped_code)
    )
    flags_cleared = (
        len(cleared & (flags | declared)) >= 3
        or bool(cleared & flag_sets)
        or (pointer_clear and "atomic_clear" in stripped_code)
    )
    details.append(
        CheckDetail(
            check_name="all_flags_cleared",
            passed=flags_cleared,
            expected="all 3 health flags cleared (atomic_clear / atomic_set(..., 0)) after the check",
            actual=f"cleared: {sorted(cleared)}",
            check_type="constraint",
        )
    )

    # Check 2d: the timeout resets the SoC (requirement 1)
    resets = bool(re.search(r"\bWDT_FLAG_RESET_SOC\b", stripped_code)) and not re.search(
        r"\bWDT_FLAG_RESET_NONE\b", stripped_code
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

    # Check 3: K_THREAD_DEFINE or k_thread_create used for worker threads
    has_threads = scoped_contains(generated_code, 'K_THREAD_DEFINE', scope='code_only') or scoped_contains(generated_code, 'k_thread_create', scope='code_only')
    details.append(
        CheckDetail(
            check_name="threads_defined",
            passed=has_threads,
            expected="K_THREAD_DEFINE or k_thread_create used for worker threads",
            actual="present" if has_threads else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Supervisor checks ALL flags before feeding (conditional on all)
    # Check that the code has some && or conditional that covers all 3 flags
    has_all_check = (
        scoped_contains(generated_code, '&&', scope='code_only')
        or (generated_code.count("atomic_get") >= 3)
    )
    details.append(
        CheckDetail(
            check_name="supervisor_checks_all_flags",
            passed=has_all_check,
            expected="Supervisor checks all 3 flags (all-flag AND condition)",
            actual="present" if has_all_check else "missing — may only check some flags",
            check_type="constraint",
        )
    )

    # Check 5: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() called for WDT device",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Cross-platform — no FreeRTOS APIs
    has_freertos = any(
        p in generated_code for p in ["xTaskCreate", "vTaskDelay", "xQueueSend"]
    )
    details.append(
        CheckDetail(
            check_name="no_freertos_apis",
            passed=not has_freertos,
            expected="No FreeRTOS APIs (wrong RTOS)",
            actual="FreeRTOS API found" if has_freertos else "clean",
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
