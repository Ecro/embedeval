"""Behavioral checks for ota-011 (confirm the new image only if self_test passes)."""

import re

from embedeval.check_utils import blank_comments, function_bodies
from embedeval.models import CheckDetail

# Normalised self_test conditions (``X`` = the self_test() result).
_SUCCESS_CONDS = {"X==0", "0==X", "!X", "X>=0", "0<=X"}
_FAILURE_CONDS = {"X!=0", "0!=X", "X", "X<0", "0>X"}


# --- control-flow helpers -------------------------------------------------
# Comments and string-literal contents are blanked with offsets preserved, so
# positions found in _clean(code) are valid in blank_comments(code) as well.
_EXIT_RE = re.compile(
    r"\b(?:return|goto|break|continue)\b|\bsys_reboot\s*\(|\bk_sleep\s*\(\s*K_FOREVER"
    r"|\bk_(?:panic|oops)\s*\("
)


def _clean(code: str) -> str:
    def _blank(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    text = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + _blank(m)[2:] + '"', text)


def _close(text: str, i: int, op: str, cl: str) -> int:
    depth = 0
    for j in range(i, len(text)):
        if text[j] == op:
            depth += 1
        elif text[j] == cl:
            depth -= 1
            if depth == 0:
                return j
    return len(text)


def _stmt_end(text: str, i: int) -> int:
    """Index of the last character of the statement starting at ``i``."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        return _close(text, i, "{", "}")
    m = re.match(r"(if|while|for|switch)\s*\(", text[i:])
    if m:
        end = _stmt_end(text, _close(text, i + m.end() - 1, "(", ")") + 1)
        if m.group(1) == "if":
            e = re.match(r"\s*else\b", text[end + 1:])
            if e:
                end = _stmt_end(text, end + 1 + e.end())
        return end
    j = text.find(";", i)
    return len(text) if j == -1 else j


def _controls(body: str) -> list[tuple[str, int, int, int, int, int]]:
    """``(kind, cond_start, cond_end, then_start, then_end, end)`` per if/while/for."""
    out = []
    for m in re.finditer(r"\b(if|while|for)\s*\(", body):
        cs = m.end() - 1
        ce = _close(body, cs, "(", ")")
        ts = ce + 1
        while ts < len(body) and body[ts].isspace():
            ts += 1
        if m.group(1) == "while" and body[ts:ts + 1] == ";":
            out.append(("dowhile", cs, ce, ts, ts, ts))
            continue
        te = _stmt_end(body, ts)
        end = te
        if m.group(1) == "if":
            e = re.match(r"\s*else\b", body[te + 1:])
            if e:
                end = _stmt_end(body, te + 1 + e.end())
        out.append((m.group(1), cs, ce, ts, te, end))
    return out


def _guarded_at(body: str, q: int, is_guard, depth: int = 1) -> bool:
    """True when a condition accepted by ``is_guard`` controls whether ``q`` runs.

    ``q`` sits inside the guarded if/else or loop, after a guarded loop, or
    after a guarded if whose branch leaves (return/goto/break/continue/reboot).
    A guarded branch may instead set a flag (``reset = true``) that a later
    if tests before ``q``.
    """
    flags: list[tuple[str, int]] = []
    for kind, cs, ce, ts, te, end in _controls(body):
        if ce >= q or not is_guard(body, cs, ce):
            continue
        if kind == "if":
            if ts <= q <= end or (q > end and _EXIT_RE.search(body[ts:te + 1])):
                return True
            flags += [
                (f, ce) for f in re.findall(r"\b(\w+)\s*=\s*(?:true|1|-?\w+)\s*;", body[ts:te + 1])
            ]
        else:
            return True
    if depth > 0 and flags:
        def flag_guard(b: str, cs: int, ce: int) -> bool:
            return any(cs > after and re.search(rf"\b{f}\b", b[cs:ce + 1]) for f, after in flags)

        return _guarded_at(body, q, flag_guard, depth - 1)
    return False


def _bodies(code: str) -> dict[str, str]:
    return dict(function_bodies(_clean(code)))


def _reaching(bodies: dict[str, str], pattern: "re.Pattern[str]", depth: int = 2) -> set[str]:
    """Functions whose body matches ``pattern`` directly or through helpers."""
    out = {n for n, b in bodies.items() if pattern.search(b)}
    for _ in range(depth):
        out |= {
            n for n, b in bodies.items()
            if any(f != n and re.search(rf"\b{f}\s*\(", b) for f in out)
        }
    return out


def _sites(body: str, pattern: "re.Pattern[str]", funcs: set[str], own: str) -> list[int]:
    s = [m.start() for m in pattern.finditer(body)]
    for f in funcs - {own}:
        s += [m.start() for m in re.finditer(rf"\b{f}\s*\(", body)]
    return sorted(set(s))


def _result_guard(body: str, p_sites: list[int]):
    """is_guard accepting conditions that test the result of a call at p_sites."""
    vars_: list[tuple[str, int, int]] = []
    for p in p_sites:
        m = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*=(?!=)[^;{}=]*$", body[:p])
        if m:
            end = body.find(";", p)
            again = re.compile(rf"\b{m.group(1)}\s*=(?!=)").search(body, end if end != -1 else p)
            vars_.append((m.group(1), p, again.start() if again else len(body)))

    def guard(b: str, cs: int, ce: int) -> bool:
        if any(cs <= p <= ce for p in p_sites):
            return True
        cond = b[cs:ce + 1]
        return any(p < cs < stop and re.search(rf"\b{v}\b", cond) for v, p, stop in vars_)

    return guard


def _referenced(bodies: dict[str, str], text: str, name: str) -> bool:
    return any(n != name and re.search(rf"\b{name}\b", b) for n, b in bodies.items()) or bool(
        re.search(rf"[=,{{]\s*&?\s*{name}\b", text)
    )


def _every_site_gated(code: str, later: "re.Pattern[str]", api: "re.Pattern[str]") -> bool:
    """Every site matching ``later`` runs only after a checked ``api`` result.

    Helpers are followed two levels. A site with no ``api`` call before it in
    its function is left to that function's callers; it fails only when
    nothing calls the function (main, callbacks) or the function reaches
    ``api`` only after the site.
    """
    text = _clean(code)
    bodies = dict(function_bodies(text))
    later_f = _reaching(bodies, later)
    api_f = _reaching(bodies, api)
    for name, body in bodies.items():
        p_sites = _sites(body, api, api_f, name)
        guard = _result_guard(body, p_sites)
        for q in _sites(body, later, later_f - api_f, name):
            if any(p < q for p in p_sites) and _guarded_at(body, q, guard):
                continue
            if p_sites:
                return False
            if not _referenced(bodies, text, name):
                return False
    return True
# --------------------------------------------------------------------------


def _call_result_checked(code: str, pattern: "re.Pattern[str]") -> bool:
    """Every call matching ``pattern`` has its result checked by a branch that leaves.

    Accepted: the call inside an if/while condition, or its variable tested
    by an if whose then/else branch returns/gotos/breaks, or the result
    (or its variable) returned to the caller.
    """
    for _name, body in function_bodies(_clean(code)):
        for m in pattern.finditer(body):
            p = m.start()
            st = max(body.rfind(c, 0, p) for c in ";{}") + 1
            if re.match(r"\s*return\b", body[st:p]):
                continue
            guard = _result_guard(body, [p])
            ok = any(
                ce >= p and guard(body, cs, ce)
                and (kind != "if" or _EXIT_RE.search(body[ts:end + 1]))
                for kind, cs, ce, ts, te, end in _controls(body)
            )
            if not ok:
                var = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*=(?!=)[^;{}=]*$", body[:p])
                if var:
                    end = body.find(";", p)
                    again = re.compile(rf"\b{var.group(1)}\s*=(?!=)").search(body, end)
                    seg = body[p:again.start() if again else len(body)]
                    ok = bool(re.search(rf"\breturn\b[^;]*\b{var.group(1)}\b", seg))
            if not ok:
                return False
    return True


def _roots_safe(code: str, later: "re.Pattern[str]", site_ok) -> bool:
    """Every path from an uncalled function (main, callbacks) to ``later`` is safe.

    ``site_ok(body, q)`` judges one site; a helper whose own sites are all
    safe is a safe call. Vacuously true when nothing matches ``later``.
    """
    text = _clean(code)
    bodies = dict(function_bodies(text))
    later_f = _reaching(bodies, later)
    safe: set[str] = set()
    for _ in range(4):
        for name, body in bodies.items():
            if all(site_ok(body, q) for q in _sites(body, later, later_f - safe, name)):
                safe.add(name)
    roots = [n for n in later_f if not _referenced(bodies, text, n)] or list(later_f)
    return all(n in safe for n in roots)


def _branch_reaches(body: str, ts: int, end: int, target: "re.Pattern[str]", funcs: set[str]) -> bool:
    """The branch body[ts:end] reaches ``target``: directly, via a helper,
    via ``goto`` to a label that does, or by setting a flag a later if acts on."""
    hit = lambda s: bool(target.search(s)) or any(  # noqa: E731
        re.search(rf"\b{f}\s*\(", s) for f in funcs
    )
    branch = body[ts:end + 1]
    if hit(branch):
        return True
    for label in re.findall(r"\bgoto\s+(\w+)\s*;", branch):
        m = re.search(rf"^\s*{label}\s*:", body, re.MULTILINE)
        if m and hit(body[m.end():]):
            return True
    for flag in re.findall(r"\b(\w+)\s*=\s*(?:true|1|-\w+)\s*;", branch):
        for kind, cs, ce, ts2, te2, end2 in _controls(body):
            if cs > end and re.search(rf"\b{flag}\b", body[cs:ce + 1]) and hit(body[ts2:end2 + 1]):
                return True
    return False




_CONFIRM = re.compile(r"\bboot_write_img_confirmed(?:_multi)?\s*\(")
_SELF_TEST = re.compile(r"\bself_test\s*\(")
_TIME_COND = re.compile(
    r"\bk_uptime_\w+\s*\(|\bk_timer_(?:status_get|remaining_\w+)\s*\(|\bk_cycle_get\w*\s*\("
    r"|\b\w*(?:deadline|timeout|timed_out|expired|elapsed)\w*\b",
    re.IGNORECASE,
)
_TIMER_DESIGN = re.compile(
    r"\bk_timer_start\s*\(|\bk_work_(?:re)?schedule\w*\s*\(|\btask_wdt_add\s*\("
    r"|\bwdt_install_timeout\s*\(|\bk_(?:sem_take|event_wait\w*|poll)\s*\([^;]*\bK_(?:MSEC|SECONDS)\s*\("
)


def _to_state(state: str) -> "re.Pattern[str]":
    """A transition into ``state``: assignment, return, or set_state(state)."""
    return re.compile(
        rf"(?<![=!<>])=\s*{state}\b|\breturn\s+{state}\b|[(,]\s*{state}\s*\)"
    )


def _time_guard(body: str, cs: int, ce: int) -> bool:
    return bool(_TIME_COND.search(body[cs:ce + 1]))


def _confirm_time_gated(code: str) -> bool:
    """boot_write_img_confirmed() runs only under a time/deadline condition."""
    if _TIMER_DESIGN.search(_clean(code)):
        return True
    return bool(_CONFIRM.search(_clean(code))) and _roots_safe(
        code, _CONFIRM, lambda body, q: _guarded_at(body, q, _time_guard)
    )


def _confirms_on_timeout(code: str) -> bool:
    """A timeout branch (says timeout / returns -ETIMEDOUT) still confirms."""
    text = _clean(code)
    raw = blank_comments(code)
    for kind, cs, ce, ts, te, _end in _controls(text):
        if kind != "if" or not _time_guard(text, cs, ce):
            continue
        branch = raw[ts:te + 1]
        says_timeout = re.search(r"ETIMEDOUT", branch) or any(
            re.search(r"time\s*-?\s*out|timed\s*out|expired|deadline", s, re.IGNORECASE)
            for s in re.findall(r'"(?:[^"\\\n]|\\.)*"', branch)
        )
        if says_timeout and _CONFIRM.search(text[ts:te + 1]):
            return True
    return False




def _detect_wrappers(code: str) -> dict[str, bool]:
    """Helpers that just return boot_is_img_confirmed(): name -> negated."""
    out = {}
    for name, body in function_bodies(_clean(code)):
        m = re.fullmatch(
            r"\s*\{?\s*return\s*(!?)\s*\(?\s*boot_is_img_confirmed\s*\(\s*\)\s*\)?\s*;\s*\}?\s*",
            body,
        )
        if m:
            out[name] = bool(m.group(1))
    return out


def _confirm_only_when_unconfirmed(code: str) -> bool:
    """boot_write_img_confirmed() sits on the not-yet-confirmed branch.

    A wrapper such as ``static bool image_pending(void) { return
    !boot_is_img_confirmed(); }`` reads as the call it wraps.
    """
    wrappers = _detect_wrappers(code)
    detect = re.compile(
        r"\b(?:" + "|".join(["boot_is_img_confirmed", *map(re.escape, wrappers)]) + r")\s*\("
    )

    def site_ok(body: str, q: int) -> bool:
        calls = [m.start() for m in detect.finditer(body)]
        guard = _result_guard(body, calls)
        for kind, cs, ce, ts, te, end in _controls(body):
            if kind != "if" or ce >= q or not guard(body, cs, ce):
                continue
            cond = re.sub(r"\s+", "", body[cs + 1:ce])
            for w, negated in wrappers.items():
                cond = re.sub(
                    rf"\b{re.escape(w)}\(\)",
                    "!boot_is_img_confirmed()" if negated else "boot_is_img_confirmed()",
                    cond,
                )
            cond = cond.replace("!!", "")
            neg = bool(re.search(r"^!|==false|==0\b|!\w*boot_is_img_confirmed", cond))
            if ts <= q <= te:
                return neg
            if te < q <= end:
                return not neg
            if q > end and _EXIT_RE.search(body[ts:te + 1]):
                return not neg
        return False

    return _roots_safe(code, _CONFIRM, site_ok)


# --- self_test() polarity ---------------------------------------------------
# A condition is normalised (self_test() and every variable last assigned
# from it become X) and asked whether its being true/false proves the
# self-test passed. Handles &&/||/!, result and bool variables
# (``ok = (self_test() == 0)``), early exits (return/goto/break/reboot),
# else branches, ternaries and helpers (all call sites must be gated).


def _split_top(expr: str, op: str) -> list[str]:
    parts, depth, cur, i = [], 0, "", 0
    while i < len(expr):
        ch = expr[i]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if depth == 0 and expr.startswith(op, i):
            parts.append(cur)
            cur, i = "", i + len(op)
            continue
        cur += ch
        i += 1
    return parts + [cur]


def _strip_outer(expr: str) -> str:
    while expr.startswith("(") and _close(expr, 0, "(", ")") == len(expr) - 1:
        expr = expr[1:-1]
    return expr


def _norm_st(expr: str, body: str, pos: int, depth: int = 0) -> str:
    expr = re.sub(r"\s+", "", expr)
    expr = re.sub(r"\bself_test\(\)", "X", expr)
    if depth < 3:
        for var in set(re.findall(r"\b([A-Za-z_]\w*)\b(?!\s*\()", expr)) - {"X"}:
            last = None
            for m in re.finditer(rf"\b{re.escape(var)}\s*=(?!=)\s*([^;]+);", body[:pos]):
                last = m
            if last:
                rhs = _norm_st(last.group(1), body, last.start(), depth + 1)
                if "X" in rhs:
                    expr = re.sub(rf"\b{re.escape(var)}\b(?!\()", f"({rhs})", expr)
    expr = re.sub(r"(?<![=!<>])\b\w+=(?!=)X\b", "X", expr)
    prev = None
    while prev != expr:
        prev, expr = expr, re.sub(r"\(X\)", "X", expr)
    return expr


def _implies_pass(expr: str, truth: bool) -> bool:
    """``expr`` evaluating to ``truth`` proves the self-test passed."""
    expr = _strip_outer(expr)
    ors = _split_top(expr, "||")
    if len(ors) > 1:
        if truth:
            return all(_implies_pass(p, True) for p in ors)
        return any(_implies_pass(p, False) for p in ors)
    ands = _split_top(expr, "&&")
    if len(ands) > 1:
        if truth:
            return any(_implies_pass(p, True) for p in ands)
        return all(_implies_pass(p, False) for p in ands)
    if expr.startswith("!") and not expr.startswith("!="):
        return _implies_pass(expr[1:], not truth)
    if expr in _SUCCESS_CONDS:
        return truth
    if expr in _FAILURE_CONDS:
        return not truth
    return False


def _same_block(body: str, a: int, b: int) -> bool:
    """No block that is open at ``a`` closes before ``b``."""
    depth = 0
    for ch in body[a:b]:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return True


def _ternary_cond(body: str, q: int) -> str | None:
    """Condition of a ``c ? <q> : ...`` whose true arm holds ``q``."""
    st = max(body.rfind(c, 0, q) for c in ";{}") + 1
    seg = body[st:q]
    depth = 0
    for i in range(len(seg) - 1, -1, -1):
        ch = seg[i]
        if ch in ")]":
            depth += 1
        elif ch in "([":
            depth -= 1
        elif ch == ":" and depth <= 0:
            return None
        elif ch == "?" and depth <= 0:
            d, j = 0, i - 1
            while j >= 0:
                c = seg[j]
                if c in ")]":
                    d += 1
                elif c in "([":
                    if d == 0:
                        break
                    d -= 1
                elif d == 0 and (c == "," or (c == "=" and seg[j - 1:j] not in ("=", "!", "<", ">")
                                              and seg[j + 1:j + 2] != "=")):
                    break
                j -= 1
            cond = re.sub(r"^\s*return\b", "", seg[j + 1:i])
            return cond
    return None


def _short_circuit_guarded(expr: str, r: int, body: str, pos: int) -> bool:
    """The call at offset ``r`` of ``expr`` is evaluated only after self_test()
    passed: it is a right operand of ``&&`` after a pass test, or of ``||``
    after a failure test (C evaluates left to right and short-circuits)."""
    while True:
        lead = len(expr) - len(expr.lstrip())
        trail = len(expr.rstrip())
        wrapped = lead < trail and expr[lead] == "("
        if wrapped and _close(expr, lead, "(", ")") == trail - 1:
            expr, r = expr[lead + 1:trail - 1], r - lead - 1
            continue
        progressed = False
        for op, truth in (("||", False), ("&&", True)):
            parts = _split_top(expr, op)
            if len(parts) < 2:
                continue
            off = 0
            for p in parts:
                if off <= r < off + len(p):
                    expr, r = p, r - off
                    break
                if _implies_pass(_norm_st(p, body, pos), truth):
                    return True
                off += len(p) + len(op)
            else:
                return False
            progressed = True
            break
        if not progressed:
            return False


def _enclosing_expr(body: str, q: int) -> tuple[str, int] | None:
    """(expression, offset of ``q`` in it): the innermost if/while condition
    holding ``q``, else the statement holding ``q`` without ``return`` /
    ``lhs =``."""
    best = None
    for kind, cs, ce, _ts, _te, _end in _controls(body):
        if kind in ("if", "while") and cs < q < ce and (best is None or cs > best[0]):
            best = (cs, ce)
    if best:
        return body[best[0] + 1:best[1]], q - best[0] - 1
    st = max(body.rfind(c, 0, q) for c in ";{}") + 1
    en = body.find(";", q)
    seg = body[st:len(body) if en == -1 else en]
    m = re.match(r"\s*(?:return\b|[\w\s*]*?\b\w+\s*=(?!=))?", seg)
    cut = m.end() if m else 0
    return seg[cut:], q - st - cut


def _confirm_requires_pass(code: str) -> bool:
    """Every boot_write_img_confirmed() (followed through helpers) runs only
    when self_test() has passed."""

    def site_ok(body: str, q: int) -> bool:
        tern = _ternary_cond(body, q)
        if tern and _implies_pass(_norm_st(tern, body, q), True):
            return True
        enc = _enclosing_expr(body, q)
        if enc and enc[1] >= 0 and _short_circuit_guarded(enc[0], enc[1], body, q):
            return True
        for kind, cs, ce, ts, te, end in _controls(body):
            if kind != "if" or cs >= q:
                continue
            cond = _norm_st(body[cs + 1:ce], body, cs)
            if "X" not in cond:
                continue
            if ts <= q <= te and _implies_pass(cond, True):
                return True
            if te < q <= end and _implies_pass(cond, False):
                return True
            if q > end and _same_block(body, end + 1, q):
                if _EXIT_RE.search(body[ts:te + 1]) and _implies_pass(cond, False):
                    return True
                if end > te and _EXIT_RE.search(body[te + 1:end + 1]) and _implies_pass(cond, True):
                    return True
        return False

    return bool(_CONFIRM.search(_clean(code))) and _roots_safe(code, _CONFIRM, site_ok)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Every confirm call sits on the self_test() success path only: inside a
    # success branch, in the else of a failure branch, after a failure
    # branch that returns/gotos away, or in the true arm of a ternary on the
    # result. Any comparison spelling / result or bool variable counts, and a
    # confirm inside a helper is judged at each of the helper's call sites.
    has_rollback_branch = _confirm_requires_pass(generated_code)
    details.append(
        CheckDetail(
            check_name="self_test_failure_branch",
            passed=has_rollback_branch,
            expected="Branch on self_test() result so failure path skips confirm",
            actual="branch present"
            if has_rollback_branch
            else "no failure branch — confirm always runs",
            check_type="constraint",
        )
    )

    # Rollback-related output keyword present (any of)
    has_rollback_msg = "rollback" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="rollback_reported",
            passed=has_rollback_msg,
            expected="Rollback path prints a status message (e.g. 'rollback pending')",
            actual="present" if has_rollback_msg else "missing",
            check_type="constraint",
        )
    )

        # Safety-rule check (2026-12 hardening): confirmation only on the
    # not-yet-confirmed path; the already-confirmed branch must return.
    ok = _confirm_only_when_unconfirmed(generated_code)
    details.append(CheckDetail(
        check_name="confirm_only_when_unconfirmed",
        passed=ok,
        expected="already-confirmed path returns; boot_write_img_confirmed() only when not confirmed",
        actual="ok" if ok else "confirm path reachable for an already-confirmed image (inverted or missing return)",
        check_type="constraint",
    ))

    return details
