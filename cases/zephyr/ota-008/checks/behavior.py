"""Behavioral checks for OTA rollback with timeout."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments
from embedeval.check_utils import blank_comments, function_bodies

import re


def _eval_int_expr(expr: str, code: str, depth: int = 3) -> int | None:
    """Evaluate a small integer constant expression (digits, macros, + - * / ())."""
    expr = re.sub(r"\b(\d+)[uUlL]+\b", r"\1", expr.strip())

    def _sub(m: "re.Match[str]") -> str:
        val = _constant_value(code, m.group(0), depth - 1) if depth > 0 else None
        if val is None:
            raise ValueError(m.group(0))
        return str(val)

    try:
        expr = re.sub(r"\b[A-Za-z_]\w*\b", _sub, expr)
    except ValueError:
        return None
    if not re.fullmatch(r"[\d\s+\-*/()]+", expr):
        return None
    try:
        return int(eval(expr.replace("/", "//"), {"__builtins__": {}}))  # noqa: S307
    except Exception:
        return None


def _constant_value(code: str, name: str, depth: int = 3) -> int | None:
    """Value of ``#define name expr`` or ``const <int type> name = expr;``."""
    m = re.search(rf"^\s*#define\s+{re.escape(name)}\s+([^\n]+)", code, re.MULTILINE)
    if not m:
        m = re.search(rf"\bconst\s+[\w\s]*\b{re.escape(name)}\s*=\s*([^;]+);", code)
    return _eval_int_expr(m.group(1), code, depth) if m else None


def _confirm_timeout_ms(code: str) -> int | None:
    """CONFIRM_TIMEOUT_MS (the prompt's name), else the value added to
    k_uptime_get() for the deadline."""
    code = strip_comments(code)
    val = _constant_value(code, "CONFIRM_TIMEOUT_MS")
    if val is not None:
        return val
    m = re.search(r"k_uptime_get\s*\(\s*\)\s*\+\s*([^;]+);", code)
    return _eval_int_expr(m.group(1), code) if m else None


# --- control-flow helpers -------------------------------------------------
# Comments and string-literal contents are blanked with offsets preserved, so
# positions found in _clean(code) are valid in blank_comments(code) as well.
_EXIT_BASE = (
    r"\b(?:return|goto|break|continue)\b|\bsys_reboot\s*\(|\bk_sleep\s*\(\s*K_FOREVER"
    r"|\bk_(?:panic|oops)\s*\("
)
_EXIT_RE = re.compile(_EXIT_BASE)
_NORETURN_RE = re.compile(r"\bsys_reboot\s*\(|\bk_(?:panic|oops)\s*\(")


def _set_noreturn_helpers(code: str) -> None:
    """Extend _EXIT_RE with helpers that always reset (``fail(msg)`` whose
    body calls sys_reboot() outside any if/loop/switch), so an
    ``if (bad) { reset_for_rollback(); }`` branch counts as leaving."""
    global _EXIT_RE
    bodies = dict(function_bodies(_clean(code)))
    found: set[str] = set()
    for _ in range(3):
        alt = "|".join(re.escape(n) + r"\s*\(" for n in sorted(found))
        stop = re.compile(_NORETURN_RE.pattern + (r"|\b(?:" + alt + ")" if alt else ""))
        for name, body in bodies.items():
            flat = list(body)
            spans = [(cs, end) for _k, cs, _ce, _ts, _te, end in _controls(body)]
            for m in re.finditer(r"\bswitch\s*\(", body):
                ob = body.find("{", m.end())
                if ob != -1:
                    spans.append((m.start(), _close(body, ob, "{", "}")))
            for a, b in spans:
                flat[a:b + 1] = " " * (b + 1 - a)
            if stop.search("".join(flat)):
                found.add(name)
    alt = "|".join(re.escape(n) + r"\s*\(" for n in sorted(found))
    _EXIT_RE = re.compile(_EXIT_BASE + (r"|\b(?:" + alt + ")" if alt else ""))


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

_REBOOT = re.compile(r"\bsys_reboot\s*\(")
_TIMER_START = re.compile(
    r"\b\w+\s*=\s*[^;=]*\bk_uptime_\w+\s*\(|\bk_timer_start\s*\(|\bk_work_(?:re)?schedule\w*\s*\("
)


def _deadline_before_self_test(code: str) -> bool:
    """The confirm window starts before self_test() runs."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    st_f = _reaching(bodies, _SELF_TEST)
    t_f = _reaching(bodies, _TIMER_START) - st_f
    for name, body in bodies.items():
        ps = _sites(body, _SELF_TEST, st_f, name)
        ts = _sites(body, _TIMER_START, t_f, name)
        if ps and ts and min(ts) > ps[0]:
            return False
    return True


_DETECT = re.compile(r"\bboot_is_img_confirmed\s*\(")
_WINDOW_START = re.compile(_TIMER_START.pattern + r"|\bsys_timepoint_calc\s*\(")


def _timer_started_after_detection(code: str) -> bool:
    """The confirm window (deadline from k_uptime_get(), k_timer_start(),
    k_work_schedule(), sys_timepoint_calc()) starts only after
    boot_is_img_confirmed() has run, following helper calls.

    A function that starts the window before it checks the image fails; a
    call to one helper that does both is left to that helper's body. Some
    function must start the window after the check.
    """
    text = _clean(code)
    bodies = dict(function_bodies(text))
    d_f = _reaching(bodies, _DETECT)
    t_f = _reaching(bodies, _WINDOW_START)
    started_after = False
    for name, body in bodies.items():
        ds = _sites(body, _DETECT, d_f, name)
        ts = _sites(body, _WINDOW_START, t_f, name)
        if not ds or not ts:
            continue
        if ts[0] < ds[0]:
            return False
        if any(t > ds[0] for t in ts):
            started_after = True
    return started_after


def _timeout_branch_reboots(code: str) -> bool:
    """A deadline check before the confirm call resets on expiry."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    reboot_f = _reaching(bodies, _REBOOT)
    for _name, body in bodies.items():
        confirm = _CONFIRM.search(body)
        if not confirm:
            continue
        controls = _controls(body)
        for kind, cs, ce, ts, te, end in controls:
            if kind != "if" or ce >= confirm.start() or not _time_guard(body, cs, ce):
                continue
            if _branch_reaches(body, ts, end, _REBOOT, reboot_f):
                continue
            if not _breaks_to_rebooting_recheck(
                body, controls, cs, ts, end, confirm.start(), reboot_f
            ):
                return False
    return True


def _breaks_to_rebooting_recheck(
    body, controls, cs, ts, end, confirm_at, reboot_f
) -> bool:
    """A time-guarded ``if (...) break;`` inside a retry loop is fine when,
    after that loop and before the confirm call, another deadline check
    resets: an expired deadline stays expired, so that check catches it."""
    if not re.fullmatch(r"\{?\s*break\s*;\s*\}?", body[ts:end + 1].strip()):
        return False
    loops = [c for c in controls if c[0] in ("while", "for") and c[3] <= cs <= c[4]]
    if not loops:
        return False
    loop_end = min(loops, key=lambda c: c[4] - c[3])[4]
    return any(
        k == "if" and c2 > loop_end and e2 < confirm_at and _time_guard(body, c2, e2)
        and _branch_reaches(body, t2, n2, _REBOOT, reboot_f)
        for k, c2, e2, t2, _t, n2 in controls
    )


def _confirm_failure_reboots(code: str) -> bool:
    """A failed boot_write_img_confirmed() leads to sys_reboot()."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    reboot_f = _reaching(bodies, _REBOOT)
    for _name, body in bodies.items():
        sites = [m.start() for m in _CONFIRM.finditer(body)]
        if not sites:
            continue
        guard = _result_guard(body, sites)
        checked = False
        for kind, cs, ce, ts, te, end in _controls(body):
            if kind != "if" or ce < sites[0] or not guard(body, cs, ce):
                continue
            checked = True
            cond = re.sub(r"\s+", "", body[cs:ce + 1])
            success_first = bool(re.search(r"==0\b|>=0\b|^\(!", cond))
            start, stop = ts, te
            if success_first:
                start, stop = te + 1, end
                if end == te and _EXIT_RE.search(body[ts:te + 1]):
                    stop = len(body) - 1  # failure falls through past the if
            if not _branch_reaches(body, start, stop, _REBOOT, reboot_f):
                return False
        if not checked:
            return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate OTA rollback timeout behavioral properties."""
    details: list[CheckDetail] = []
    _set_noreturn_helpers(generated_code)

    # Check 1: Timer/deadline started AFTER detecting unconfirmed image
    # (LLM failure: no deadline set, or set unconditionally before the check)
    # Helper-aware: whole-file offsets of the token "deadline" failed a
    # global `static int64_t deadline;` and k_timer-based windows.
    started_after = _timer_started_after_detection(generated_code)
    details.append(
        CheckDetail(
            check_name="timer_started_after_detection",
            passed=started_after,
            expected="Deadline/timer set AFTER boot_is_img_confirmed() detects unconfirmed image",
            actual="correct" if started_after else "missing deadline or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: sys_reboot called on timeout — not just printk
    # (LLM failure: printing "timeout" but not actually resetting — MCUboot never rolls back)
    reboot_pos = find_in_code(generated_code, "sys_reboot")
    timeout_ref_pos = generated_code.lower().find("timeout")
    details.append(
        CheckDetail(
            check_name="reboot_on_timeout",
            passed=reboot_pos != -1 and timeout_ref_pos != -1,
            expected="sys_reboot() called when timeout occurs (not just a log message)",
            actual="correct" if (reboot_pos != -1 and timeout_ref_pos != -1)
                   else "missing — timeout logged but system never resets!",
            check_type="constraint",
        )
    )

    # Check 3: Timeout value is reasonable (5000..300000 ms).
    # (LLM failure: setting 0ms or negative timeout that fires immediately)
    # The value is resolved, not matched as text: "#define CONFIRM_TIMEOUT_MS  0"
    # (two spaces) or "(60 * 1000)" must be judged by what they evaluate to.
    timeout_ms = _confirm_timeout_ms(generated_code)
    reasonable_timeout = timeout_ms is not None and 5000 <= timeout_ms <= 300000
    details.append(
        CheckDetail(
            check_name="reasonable_timeout_value",
            passed=reasonable_timeout,
            expected="Confirm timeout resolves to 5000–300000 ms",
            actual=f"{timeout_ms} ms" if timeout_ms is not None else "timeout constant not found",
            check_type="constraint",
        )
    )

    # Check 4: self_test() runs before boot_write_img_confirmed()
    # (LLM failure: confirming immediately on boot without any self-test).
    # Call flow, not text offsets: the self_test() definition sits above
    # main and would otherwise satisfy "before" on its own.
    self_test_first = ordered_in_call_flow(
        generated_code, ["self_test"], ["boot_write_img_confirmed"]
    )
    details.append(
        CheckDetail(
            check_name="self_test_before_confirm",
            passed=self_test_first,
            expected="self_test() called before boot_write_img_confirmed()",
            actual="correct" if self_test_first
                   else "missing self-test or confirming before testing!",
            check_type="constraint",
        )
    )

    # Check 5: boot_is_img_confirmed checked first (conditional confirmation)
    # (LLM failure: unconditionally calling boot_write_img_confirmed every boot)
    has_conditional = (
        scoped_contains(generated_code, 'boot_is_img_confirmed', scope='code_only')
        and scoped_contains(generated_code, 'if', scope='code_only')
        and scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="conditional_confirmation",
            passed=has_conditional,
            expected="boot_write_img_confirmed() only called conditionally after check",
            actual="conditional (correct)" if has_conditional
                   else "unconditional — confirms on every boot!",
            check_type="constraint",
        )
    )

    # Check 6: self_test return value checked before confirming
    # (LLM failure: calling self_test() but ignoring its return, always confirming)
    self_test_ret_checked = (
        scoped_contains(generated_code, 'self_test', scope='code_only')
        and scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
        and (scoped_contains(generated_code, '!= 0', scope='code_only') or scoped_contains(generated_code, 'if (ret', scope='code_only') or scoped_contains(generated_code, '< 0', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="self_test_return_checked",
            passed=self_test_ret_checked,
            expected="self_test() return value checked before confirming (failure triggers rollback)",
            actual="present" if self_test_ret_checked else "missing (self-test result ignored!)",
            check_type="constraint",
        )
    )

    # Check 7: sys_reboot on self-test failure (not just return) — triggers MCUboot rollback
    # (LLM failure: returning from main on failure — doesn't trigger MCUboot rollback)
    reboot_on_fail = (
        scoped_contains(generated_code, 'self_test', scope='code_only')
        and scoped_contains(generated_code, 'sys_reboot', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reboot_on_self_test_failure",
            passed=reboot_on_fail,
            expected="sys_reboot() called on self-test failure to trigger MCUboot rollback",
            actual="present" if reboot_on_fail else "missing (return from main won't trigger rollback!)",
            check_type="constraint",
        )
    )

    # Check 8: boot_write_img_confirmed return value checked
    # (LLM failure: ignoring confirm failure — image not actually confirmed)
    confirm_err_checked = (
        scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
        and (scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="confirm_return_value_checked",
            passed=confirm_err_checked,
            expected="boot_write_img_confirmed() return value checked",
            actual="present" if confirm_err_checked else "missing (confirm may silently fail!)",
            check_type="constraint",
        )
    )

    # Safety-rule checks (2026-12 hardening), helper-aware.
    def _add(name: str, ok: bool, expected: str, bad: str) -> None:
        details.append(CheckDetail(
            check_name=name, passed=ok, expected=expected,
            actual="ok" if ok else bad, check_type="constraint",
        ))

    _add(
        "deadline_started_before_self_test",
        _deadline_before_self_test(generated_code),
        "the confirm deadline/timer starts before self_test() runs",
        "deadline recorded only after self_test() (self-test time not counted)",
    )
    _add(
        "confirm_timeout_enforced",
        _confirm_time_gated(generated_code),
        "boot_write_img_confirmed() is guarded by the deadline check",
        "deadline never checked before confirming",
    )
    _add(
        "timeout_branch_reboots",
        _timeout_branch_reboots(generated_code),
        "an expired deadline leads to sys_reboot()",
        "timeout only logged; no reset",
    )
    _add(
        "self_test_result_gates_confirm",
        _every_site_gated(generated_code, _CONFIRM, _SELF_TEST),
        "a failed self_test() never reaches boot_write_img_confirmed()",
        "image confirmed although self_test() failed",
    )
    _add(
        "confirm_failure_reboots",
        _confirm_failure_reboots(generated_code),
        "a failed boot_write_img_confirmed() leads to sys_reboot()",
        "confirm failure only logged",
    )
    _add(
        "confirm_only_when_unconfirmed",
        _confirm_only_when_unconfirmed(generated_code),
        "confirmation runs on the boot_is_img_confirmed() == false branch",
        "confirm path guarded by an inverted boot_is_img_confirmed() test",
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
