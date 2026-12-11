"""Behavioral checks for full OTA flow with rollback safety."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies
from embedeval.check_utils import strip_string_literals


def _idle_handler_text(code: str) -> str | None:
    """Code the state machine runs while in OTA_IDLE, helpers included.

    Covers ``case OTA_IDLE:`` (up to the next case label / default) and
    ``if (... == OTA_IDLE) {...}``; calls into the file's own helpers are
    followed two levels deep. None when no IDLE handler is recognisable.
    """
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))
    parts = []
    for m in re.finditer(r"\bcase\s+OTA_IDLE\s*:", text):
        nxt = re.compile(r"\bcase\s+\w+\s*:|\bdefault\s*:").search(text, m.end())
        parts.append(text[m.end(): nxt.start() if nxt else len(text)])
    for m in re.finditer(r"\bif\s*\([^{;]*==\s*OTA_IDLE\s*\)\s*\{", text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        parts.append(text[m.end():i])
    if not parts:
        return None
    # `case OTA_X:` labels (state-name tables, the handler's own switch) are
    # not transitions; only assignments and calls are.
    parts = [re.sub(r"\bcase\s+\w+\s*:", " ", p) for p in parts]
    seen: set[str] = set()
    frontier = "\n".join(parts)
    out = frontier
    for _ in range(2):
        called = [n for n in re.findall(r"\b(\w+)\s*\(", frontier) if n in bodies and n not in seen]
        seen.update(called)
        frontier = "\n".join(bodies[n] for n in called)
        out += "\n" + re.sub(r"\bcase\s+\w+\s*:", " ", frontier)
    return out


def _drop_one_shot(idle: str, code: str) -> str:
    """IDLE text without blocks guarded by a one-shot flag.

    ``if (!checked) { checked = true; ...OTA_CONFIRMING... }`` enters
    CONFIRMING once per boot, so it cannot restart an expired window. The
    flag counts as one-shot only if nothing else in the file clears it.
    """
    text = strip_string_literals(blank_comments(code))
    out = idle
    for m in re.finditer(
        r"\bif\s*\(\s*(!?)\s*(\w+)\s*\)\s*\{\s*\2\s*=\s*(true|false|1|0)\s*;", idle
    ):
        neg, flag, val = m.groups()
        if (neg == "!") != (val in ("true", "1")):
            continue
        reset = "false|0" if neg == "!" else "true|1"
        resets = [
            r for r in re.finditer(rf"(?<![\w.>])({flag})\s*=\s*(?:{reset})\b", text)
            if not re.search(r"\b(?:bool|int|uint\w*|char)\s*$", text[: r.start()])
        ]
        if resets:
            continue
        depth, i = 1, m.end()
        while i < len(idle) and depth:
            depth += {"{": 1, "}": -1}.get(idle[i], 0)
            i += 1
        out = out.replace(idle[m.start():i], " ", 1)
    return out


_DOWNLOAD_START = re.compile(r"\bOTA_DOWNLOADING\b|\b(?:ota_do_download|flash_img_init\w*)\s*\(")
_IS_CONFIRMED_IF = re.compile(r"\bif\s*\(\s*boot_is_img_confirmed\s*\(\s*\)\s*\)")
_NOT_CONFIRMED_IF = re.compile(r"\bif\s*\(\s*!\s*boot_is_img_confirmed\s*\(\s*\)\s*\)")


def _confirmed_only_flag(code: str, flag: str) -> bool:
    """True when ``flag`` can only become true while the image is confirmed.

    Every assignment must be false/0, ``boot_is_img_confirmed()`` itself, or
    sit inside an ``if (boot_is_img_confirmed())`` branch; any other write
    (including ``|=``, ``++``) disqualifies the flag.
    """
    text = _clean(code)
    if re.search(rf"(?<![\w.>]){flag}\s*(?:[-+|&^]=|\+\+|--)|(?:\+\+|--)\s*{flag}\b", text):
        return False
    guarded = []
    for m in _IS_CONFIRMED_IF.finditer(text):
        ts = m.end()
        guarded.append((ts, _stmt_end(text, ts)))
    # `if (!boot_is_img_confirmed()) {...} else <stmt>`: the else arm (also an
    # `else if (...)` chain) runs only while the image is confirmed.
    for m in _NOT_CONFIRMED_IF.finditer(text):
        te = _stmt_end(text, m.end())
        e = re.match(r"\s*else\b", text[te + 1:])
        if e:
            es = te + 1 + e.end()
            guarded.append((es, _stmt_end(text, es)))
    for a in re.finditer(rf"(?<![\w.>]){flag}\s*=(?!=)\s*([^;]+)", text):
        val = a.group(1).strip()
        if re.fullmatch(r"false|0", val):
            continue
        if re.fullmatch(r"boot_is_img_confirmed\s*\(\s*\)", val):
            continue
        # Any value written while the image is confirmed (``req = (magic !=
        # X)``) is fine: the image cannot become unconfirmed later in a boot.
        if any(s <= a.start() <= e for s, e in guarded):
            continue
        return False
    return True


def _download_gated_by_flag(idle: str, code: str) -> bool:
    """Every download start in the IDLE text sits under ``if (flag ...)``
    where ``flag`` is set true only while the image is confirmed."""
    regions = []
    for m in re.finditer(r"\bif\s*\(", idle):
        ce = _close(idle, m.end() - 1, "(", ")")
        cond = idle[m.end():ce].strip()
        terms = [t.strip() for t in cond.split("&&")]
        if "||" in cond or not any(re.fullmatch(r"\w+", t) for t in terms):
            continue
        flags = [t for t in terms if re.fullmatch(r"\w+", t)]
        if not any(_confirmed_only_flag(code, f) for f in flags):
            continue
        ts = ce + 1
        regions.append((ts, _stmt_end(idle, ts)))
    sites = [m.start() for m in _DOWNLOAD_START.finditer(idle)]
    return bool(sites) and all(any(s <= q <= e for s, e in regions) for q in sites)


def _confirm_function_body(code: str) -> str | None:
    """Body of the function that calls boot_write_img_confirmed()."""
    text = strip_string_literals(blank_comments(code))
    for _name, body in function_bodies(text):
        if re.search(r"\bboot_write_img_confirmed\s*\(", body):
            return body
    return None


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




def _confirm_only_when_unconfirmed(code: str) -> bool:
    """boot_write_img_confirmed() sits on the not-yet-confirmed branch."""
    def site_ok(body: str, q: int) -> bool:
        calls = [m.start() for m in re.finditer(r"\bboot_is_img_confirmed\s*\(", body)]
        guard = _result_guard(body, calls)
        for kind, cs, ce, ts, te, end in _controls(body):
            if kind != "if" or ce >= q or not guard(body, cs, ce):
                continue
            cond = re.sub(r"\s+", "", body[cs + 1:ce])
            neg = bool(re.search(r"^!|==false|==0\b|!\w*boot_is_img_confirmed", cond))
            if ts <= q <= te:
                return neg
            if te < q <= end:
                return not neg
            if q > end and _EXIT_RE.search(body[ts:te + 1]):
                return not neg
        return False

    return _roots_safe(code, _CONFIRM, site_ok)


_UPGRADE = re.compile(r"\bboot_request_upgrade(?:_multi)?\s*\(")
# Aborting a download = erasing the partly written upload slot.
_ABORT = re.compile(r"\bboot_erase_img_bank\s*\(|\bflash_area_(?:erase|flatten)\s*\(")
_IMG_WRITE = re.compile(r"\bflash_img_buffered_write\s*\(")
_WRITE = re.compile(r"\bflash_img_(?:buffered_write|init|init_id)\s*\(")
_BYTES = re.compile(r"\bflash_img_bytes_written\s*\(")


def _confirming_before_reboot(code: str) -> bool:
    """A verify path moves to OTA_CONFIRMING without a reboot in between."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    done_f = _reaching(bodies, _UPGRADE)
    to_conf = _to_state("OTA_CONFIRMING")
    confirmed_guard = lambda b, cs, ce: "boot_is_img_confirmed" in b[cs:ce + 1]  # noqa: E731
    for name, body in bodies.items():
        p_sites = _sites(body, _UPGRADE, done_f, name)
        for q in (m.start() for m in to_conf.finditer(body)):
            for p in p_sites:
                between = body[p:q]
                if p < q and not re.search(
                    r"\bsys_reboot\s*\(|\bcase\s+\w+\s*:|\bdefault\s*:", between
                ) and not _guarded_at(body, q, confirmed_guard):
                    return True
    return False


def _download_failure_redownloads(code: str) -> bool:
    """The failure branch of a download step goes back to OTA_DOWNLOADING."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    write_f = _reaching(bodies, _WRITE)
    to_dl = _to_state("OTA_DOWNLOADING")
    for name, body in bodies.items():
        p_sites = _sites(body, _WRITE, write_f, name)
        guard = _result_guard(body, p_sites)
        for kind, cs, ce, ts, te, _end in _controls(body):
            if kind == "if" and guard(body, cs, ce):
                cond = body[cs:ce + 1]
                failure = re.search(r"<\s*0|!=\s*0|\(\s*!?\s*\w+\s*\)|\berr|\bfail", cond)
                if failure and not re.search(r"==\s*0|>=\s*0", cond) and to_dl.search(body[ts:te + 1]):
                    return True
    return False


def _write_failure_aborts(code: str) -> bool:
    """Every checked flash_img_buffered_write() failure erases the upload slot."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    abort_f = _reaching(bodies, _ABORT) - _reaching(bodies, _UPGRADE) - _reaching(
        bodies, _IMG_WRITE
    )
    aborts = lambda s: bool(_ABORT.search(s)) or any(  # noqa: E731
        re.search(rf"\b{f}\s*\(", s) for f in abort_f
    )
    for name, body in bodies.items():
        p_sites = [m.start() for m in _IMG_WRITE.finditer(body)]
        if not p_sites:
            continue
        guard = _result_guard(body, p_sites)
        for kind, cs, ce, ts, te, end in _controls(body):
            if kind != "if" or not guard(body, cs, ce):
                continue
            cond = body[cs:ce + 1]
            if re.search(r"==\s*0|>=\s*0", cond):
                continue  # success branch
            branch = body[ts:te + 1]
            if aborts(branch):
                continue
            if aborts(body[end:]):
                continue  # abort after the loop / at a cleanup label
            callers = [b for n, b in bodies.items() if n != name and re.search(rf"\b{name}\s*\(", b)]
            if any(aborts(b) for b in callers):
                continue
            return False
    return True


def _call_args(text: str, pattern: "re.Pattern[str]") -> list[list[str]]:
    """Top-level argument strings of every call matching ``pattern``."""
    out = []
    for m in pattern.finditer(text):
        i = text.find("(", m.start())
        j = _close(text, i, "(", ")")
        args, depth, cur = [], 0, ""
        for ch in text[i + 1:j]:
            if ch == "," and depth == 0:
                args.append(cur.strip())
                cur = ""
                continue
            depth += {"(": 1, ")": -1}.get(ch, 0)
            cur += ch
        args.append(cur.strip())
        out.append(args)
    return out


def _const_value(code: str, arg: str) -> int | None:
    """0/1 for false/true/BOOT_UPGRADE_*/literals/#defines; None when unknown."""
    arg = arg.strip().strip("()").strip()
    known = {"false": 0, "true": 1, "BOOT_UPGRADE_TEST": 0, "BOOT_UPGRADE_PERMANENT": 1}
    if arg in known:
        return known[arg]
    if re.fullmatch(r"\d+[uU]?", arg):
        return int(arg.rstrip("uU"))
    if re.fullmatch(r"[A-Za-z_]\w*", arg):
        m = re.search(rf"#define\s+{arg}\s+\(?\s*(\w+)\s*\)?\s*$", code, re.MULTILINE)
        if m and m.group(1) != arg:
            return _const_value(code, m.group(1))
    return None


def _flushed(code: str) -> bool:
    """Some image write passes a flush argument that is not constant false."""
    return any(
        len(args) == 4 and _const_value(code, args[3]) != 0
        for args in _call_args(_clean(code), _IMG_WRITE)
    )


def _upgrade_is_test(code: str) -> bool:
    """boot_request_upgrade() asks for a test (revertible) swap."""
    calls = _call_args(_clean(code), _UPGRADE)
    return bool(calls) and all(args and _const_value(code, args[-1]) != 1 for args in calls)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate full OTA state machine behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: State machine structure (loop with state dispatch)
    # (LLM failure: linear flow without state machine)
    has_while = scoped_contains(generated_code, 'while', scope='code_only')
    has_switch_or_if_states = (
        scoped_contains(generated_code, 'switch', scope='code_only') and scoped_contains(generated_code, 'OTA_', scope='code_only')
    ) or (
        scoped_contains(generated_code, 'OTA_DOWNLOADING', scope='code_only') and scoped_contains(generated_code, 'OTA_VERIFYING', scope='code_only')
        and scoped_contains(generated_code, 'if', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="state_machine_loop",
            passed=has_while and has_switch_or_if_states,
            expected="while loop with switch/if dispatching on OTA state",
            actual="present" if (has_while and has_switch_or_if_states) else "missing (linear flow without state machine)",
            check_type="constraint",
        )
    )

    # (Former check 2 "verify_before_reboot" compared whole-file offsets of
    # the verify and reboot calls, which depends on the order the helpers are
    # defined in; verify_result_gates_reboot below checks the transition.)

    # Check 3: Self-test before confirmation
    # (LLM failure: calling boot_write_img_confirmed without self-test)
    has_self_test = scoped_contains(generated_code, 'self_test', scope='code_only') or scoped_contains(generated_code, 'selftest', scope='code_only')
    self_test_pos = find_in_code(generated_code, "self_test")
    confirm_pos = find_in_code(generated_code, "boot_write_img_confirmed")
    details.append(
        CheckDetail(
            check_name="self_test_before_confirm",
            passed=has_self_test and self_test_pos != -1 and confirm_pos != -1 and self_test_pos < confirm_pos,
            expected="self_test() called before boot_write_img_confirmed()",
            actual="correct" if (has_self_test and self_test_pos < confirm_pos) else "missing or wrong order (confirming before self-test!)",
            check_type="constraint",
        )
    )

    # Check 4: Rollback path (boot_is_img_confirmed check before writing confirm)
    # (LLM failure: confirming unconditionally, no rollback possible)
    check_pos = find_in_code(generated_code, "boot_is_img_confirmed")
    write_pos = find_in_code(generated_code, "boot_write_img_confirmed")
    details.append(
        CheckDetail(
            check_name="check_before_confirm",
            passed=check_pos != -1 and write_pos != -1 and check_pos < write_pos,
            expected="boot_is_img_confirmed() checked before boot_write_img_confirmed()",
            actual="correct" if (check_pos != -1 and write_pos != -1 and check_pos < write_pos) else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 5: Timeout or bounded confirm window
    # (LLM failure: infinite wait with no rollback timeout)
    has_timeout = any(
        t in generated_code
        for t in ["timeout", "TIMEOUT", "deadline", "k_uptime", "K_TIMEOUT", "ETIMEDOUT"]
    )
    details.append(
        CheckDetail(
            check_name="confirm_timeout",
            passed=has_timeout,
            expected="Confirmation timeout implemented (allow rollback if hung)",
            actual="present" if has_timeout else "missing (no rollback timeout — dangerous!)",
            check_type="constraint",
        )
    )

    # Check 6: Error path returns to IDLE rather than hanging
    has_idle_on_error = scoped_contains(generated_code, 'OTA_IDLE', scope='code_only') and (
        "failed" in generated_code.lower() or "error" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="idle_on_error",
            passed=has_idle_on_error,
            expected="On error, state machine returns to OTA_IDLE",
            actual="present" if has_idle_on_error else "missing (hangs on error?)",
            check_type="constraint",
        )
    )

    # Check 7: State machine completeness — all required OTA states defined
    # (LLM failure: missing states like CONFIRMING or REBOOTING — incomplete state machine)
    required_states = [
        "OTA_IDLE",
        "OTA_DOWNLOADING",
        "OTA_VERIFYING",
        "OTA_REBOOTING",
        "OTA_CONFIRMING",
    ]
    missing_states = [s for s in required_states if s not in generated_code]
    details.append(
        CheckDetail(
            check_name="state_machine_complete",
            passed=len(missing_states) == 0,
            expected=f"All OTA states defined: {', '.join(required_states)}",
            actual="complete" if not missing_states else f"missing states: {missing_states}",
            check_type="constraint",
        )
    )

    # Check 8: Rollback path — the partly written slot is erased on a
    # download error
    # (LLM failure: only happy path — partial image left behind)
    has_rollback_abort = bool(_ABORT.search(_clean(generated_code)))
    details.append(
        CheckDetail(
            check_name="rollback_abort_on_download_error",
            passed=has_rollback_abort,
            expected="boot_erase_img_bank(flash_img_get_upload_slot()) on a download error",
            actual="present" if has_rollback_abort else "missing (partial image left in the slot)",
            check_type="constraint",
        )
    )

    # Check 9: Self-test return value checked before confirming
    # (LLM failure: calling self_test() but ignoring its return value, always confirming)
    import re as _re
    self_test_ret_checked = (
        scoped_contains(generated_code, 'self_test', scope='code_only')
        and scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
        and (scoped_contains(generated_code, '!= 0', scope='code_only') or scoped_contains(generated_code, '< 0', scope='code_only')
             or bool(_re.search(r'if\s*\(\s*(?:ret|rc|result|err|status)\b', generated_code)))
    )
    details.append(
        CheckDetail(
            check_name="self_test_return_checked",
            passed=self_test_ret_checked,
            expected="self_test() return value checked before boot_write_img_confirmed()",
            actual="present" if self_test_ret_checked else "missing (self-test result ignored!)",
            check_type="constraint",
        )
    )

    # Check 11: a failed confirmation must not lead to a new download.
    # The prompt sends every failure back to OTA_IDLE. While the image is
    # still unconfirmed (self-test failed / confirm timed out), the other slot
    # holds the previous good image MCUboot reverts to; starting a download
    # from IDLE then overwrites the rollback image. Downloads started from
    # IDLE must therefore be gated on boot_is_img_confirmed() (or the confirm
    # step must reboot into the rollback instead of returning to IDLE).
    idle = _idle_handler_text(generated_code)
    confirm_body = _confirm_function_body(generated_code) or ""
    confirm_reboots = bool(re.search(r"\bsys_reboot\s*\(", confirm_body))
    idle_downloads = idle is not None and bool(_DOWNLOAD_START.search(idle))
    # Gated directly, or through a request flag that is only ever set true
    # under boot_is_img_confirmed() (`if (update_requested) ... DOWNLOADING`).
    idle_gated = idle is not None and (
        "boot_is_img_confirmed" in idle or _download_gated_by_flag(idle, generated_code)
    )
    no_redownload = not idle_downloads or idle_gated or confirm_reboots
    details.append(
        CheckDetail(
            check_name="no_redownload_while_unconfirmed",
            passed=no_redownload,
            expected="IDLE starts a new download only when boot_is_img_confirmed() is true",
            actual=(
                "download from IDLE gated on confirmed image" if no_redownload
                else "IDLE re-downloads after a failed confirmation (overwrites the rollback image)"
            ),
            check_type="constraint",
        )
    )

    # Check 12: once the 30 s confirm window has expired the image must stay
    # unconfirmed. Re-entering CONFIRMING from IDLE restarts a per-call
    # deadline, so a later self-test pass confirms the image after all.
    idle_reconfirms = idle is not None and bool(
        re.search(r"\bOTA_CONFIRMING\b|\bota_do_confirm\s*\(", _drop_one_shot(idle, generated_code))
    )
    window_restarts = bool(re.search(r"=\s*k_uptime_get\s*\(", confirm_body))
    no_reconfirm = not (idle_reconfirms and window_restarts)
    details.append(
        CheckDetail(
            check_name="no_confirm_retry_after_timeout",
            passed=no_reconfirm,
            expected="After a confirm failure/timeout, IDLE does not re-enter CONFIRMING with a fresh window",
            actual=(
                "confirm window not restarted" if no_reconfirm
                else "IDLE re-enters CONFIRMING and restarts the 30 s window — late confirmation possible"
            ),
            check_type="constraint",
        )
    )

    # Safety-rule checks (2026-12 hardening). Each follows helpers two levels
    # deep and accepts any state-machine shape; see the _flow helpers above.
    def _add(name: str, ok: bool, expected: str, bad: str) -> None:
        details.append(CheckDetail(
            check_name=name, passed=ok, expected=expected,
            actual="ok" if ok else bad, check_type="constraint",
        ))

    _add(
        "self_test_result_gates_confirm",
        _every_site_gated(generated_code, _CONFIRM, _SELF_TEST),
        "boot_write_img_confirmed() runs only after self_test() passed (result checked)",
        "confirmation reachable before self_test() or when it fails",
    )
    _add(
        "verify_result_gates_reboot",
        _every_site_gated(generated_code, _to_state("OTA_REBOOTING"), _UPGRADE),
        "OTA_REBOOTING entered only after boot_request_upgrade() succeeded",
        "REBOOTING reachable without a checked boot_request_upgrade() (VERIFYING skipped or ignored)",
    )
    _add(
        "confirm_timeout_enforced",
        _confirm_time_gated(generated_code),
        "confirmation is bounded by a 30 s deadline/timer",
        "no deadline condition guards boot_write_img_confirmed()",
    )
    _add(
        "no_confirm_on_timeout",
        not _confirms_on_timeout(generated_code),
        "the timeout branch does not confirm the image",
        "image confirmed in the timeout branch",
    )
    _add(
        "confirm_only_after_reboot",
        not _confirming_before_reboot(generated_code),
        "verify leads to REBOOTING; CONFIRMING only in the new image",
        "verify moves to CONFIRMING without rebooting",
    )
    _add(
        "download_failure_returns_idle",
        not _download_failure_redownloads(generated_code),
        "a failed download returns to OTA_IDLE",
        "download failure re-enters OTA_DOWNLOADING",
    )
    _add(
        "write_failure_aborts_dfu",
        _write_failure_aborts(generated_code),
        "a flash_img_buffered_write() failure erases the partly written slot",
        "write failure leaves a partial image in the upload slot",
    )
    _add(
        "verify_checks_bytes_written",
        _every_site_gated(generated_code, _UPGRADE, _BYTES),
        "boot_request_upgrade() only after flash_img_bytes_written() matched the image size",
        "the image is marked without checking how much of it was written",
    )
    _add(
        "last_chunk_flushed",
        _flushed(generated_code),
        "flash_img_buffered_write(..., true) flushes the last chunk",
        "flush is never set: the buffered tail of the image is never written",
    )
    _add(
        "upgrade_requested_as_test",
        _upgrade_is_test(generated_code),
        "boot_request_upgrade(BOOT_UPGRADE_TEST), so an unconfirmed image is reverted",
        "permanent upgrade requested (no rollback possible) or upgrade missing",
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
