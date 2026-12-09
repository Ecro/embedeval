"""Behavioral checks for I2C clock stretching timeout handling."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, function_bodies, resolve_define
from embedeval.check_utils import check_no_cross_platform_apis, has_output_call
from embedeval.check_utils import scoped_contains


_I2C_READ_APIS = {
    "i2c_read",
    "i2c_read_dt",
    "i2c_burst_read",
    "i2c_burst_read_dt",
    "i2c_write_read",
    "i2c_write_read_dt",
    "i2c_transfer",
    "i2c_transfer_dt",
}
_TIME_APIS = {
    "k_uptime_get",
    "k_uptime_get_32",
    "k_uptime_delta",
    "k_uptime_ticks",
    "k_cycle_get_32",
    "k_cycle_get_64",
    "sys_timepoint_expired",
    "sys_timepoint_timeout",
    "sys_clock_tick_get",
    "sys_clock_tick_get_32",
    "k_timer_status_get",
    "k_timer_remaining_get",
    "k_timer_remaining_ticks",
}


def _blank_strings(code: str) -> str:
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _loop_spans(code: str) -> list[tuple[int, int]]:
    """Every for/while/do loop *including* its header / do-while condition."""
    spans: list[tuple[int, int]] = []
    for m in re.finditer(r"\b(for|while)\s*\(|\bdo\b", code):
        pos = m.end()
        if m.group(1):
            depth = 1
            while pos < len(code) and depth:
                depth += {"(": 1, ")": -1}.get(code[pos], 0)
                pos += 1
        while pos < len(code) and code[pos].isspace():
            pos += 1
        if pos >= len(code) or code[pos] == ";":
            continue  # do-while tail or empty loop
        if code[pos] == "{":
            depth, end = 0, pos
            while end < len(code):
                depth += {"{": 1, "}": -1}.get(code[end], 0)
                if depth == 0:
                    break
                end += 1
        else:
            end = code.find(";", pos)
            end = len(code) if end == -1 else end
        if m.group(0) == "do":  # include the trailing while (...)
            semi = code.find(";", end)
            end = len(code) if semi == -1 else semi
        spans.append((m.start(), end))
    return spans


def _loop_reaches_both(code: str, first: set[str], second: set[str]) -> bool:
    """Some loop (header + body) reaches an API of each set, following helpers."""
    blanked = _blank_strings(blank_comments(code))
    bodies = dict(function_bodies(blanked))
    call = re.compile(r"\b(\w+)\s*\(")

    def reaches(text: str, targets: set[str], budget: int, seen: frozenset[str]) -> bool:
        for match in call.finditer(text):
            name = match.group(1)
            if name in targets:
                return True
            if budget > 0 and name in bodies and name not in seen:
                if reaches(bodies[name], targets, budget - 1, seen | {name}):
                    return True
        return False

    return any(
        reaches(blanked[s:e], first, 3, frozenset())
        and reaches(blanked[s:e], second, 3, frozenset())
        for s, e in _loop_spans(blanked)
    )


def _value(code: str, token: str) -> int | None:
    token = token.strip().rstrip("UuLl")
    if token.isdigit():
        return int(token)
    return resolve_define(code, token)


def _has_100ms(code: str) -> bool:
    """K_MSEC(100) (macros resolved), or 100 ms added to / compared with a
    clock reading on the same line (``k_uptime_get() - start >= 100``)."""
    text = _blank_strings(blank_comments(code))
    for arg in re.findall(r"\bK_MSEC\s*\(\s*(\w+)\s*\)", text):
        if _value(text, arg) == 100:
            return True
    time_line = re.compile(
        r"\b(?:" + "|".join(sorted(_TIME_APIS)) + r")\s*\(|deadline|elapsed|uptime",
        re.IGNORECASE,
    )
    right = re.compile(r"(?:[<>]=?|\+)\s*\(?\s*(\w+)")
    left = re.compile(r"(\w+)\s*\)?\s*(?:[<>]=?|\+)")
    for line in text.splitlines():
        if "->" in line or not time_line.search(line):
            continue
        tokens = right.findall(line) + left.findall(line)
        if any(_value(text, tok) == 100 for tok in tokens):
            return True
    return False

def _k_forever_used(code: str) -> bool:
    """True when K_FOREVER appears anywhere but as a K_TIMEOUT_EQ() operand."""
    code = re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), blank_comments(code)
    )
    for match in re.finditer(r"\bK_FOREVER\b", code):
        depth, pos = 0, match.start() - 1
        while pos >= 0:
            if code[pos] == ")":
                depth += 1
            elif code[pos] == "(":
                if depth == 0:
                    break
                depth -= 1
            elif code[pos] in ";{}" and depth == 0:
                pos = -1
                break
            pos -= 1
        callee = re.search(r"(\w+)\s*$", code[:pos]) if pos >= 0 else None
        if not (callee and callee.group(1) == "K_TIMEOUT_EQ"):
            return True
    return False


# --- error-path helper (shared by spi-i2c cases; kept local so the case is self-contained) ---
_SIG_RE = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", re.MULTILINE | re.DOTALL)
_ZERO_RET = {"", "0", "(0)", "0u", "0U", "false"}


def _noise_blanked(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)


def _match_close(text: str, i: int, op: str, cl: str) -> int:
    depth = 0
    for j in range(i, len(text)):
        if text[j] == op:
            depth += 1
        elif text[j] == cl:
            depth -= 1
            if depth == 0:
                return j
    return len(text) - 1


def _func_spans(text: str) -> list[tuple[str, int, int]]:
    spans = []
    for m in _SIG_RE.finditer(text):
        if m.group(1) in ("if", "for", "while", "switch"):
            continue
        spans.append((m.group(1), m.end() - 1, _match_close(text, m.end() - 1, "{", "}")))
    return spans


def _statement_end(text: str, i: int) -> int:
    """Index just past the statement starting at (or after whitespace from) i."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i >= len(text):
        return i
    if text[i] == "{":
        return _match_close(text, i, "{", "}") + 1
    m = re.match(r"(if|for|while|switch)\s*\(", text[i:])
    if m:
        close = _match_close(text, i + m.end() - 1, "(", ")")
        end = _statement_end(text, close + 1)
        if m.group(1) == "if":
            e = re.match(r"\s*else\b", text[end:])
            if e:
                end = _statement_end(text, end + e.end())
        return end
    if re.match(r"do\b", text[i:]):
        end = _statement_end(text, i + 2)
        semi = text.find(";", end)
        return len(text) if semi == -1 else semi + 1
    depth = 0
    for j in range(i, len(text)):
        if text[j] in "([":
            depth += 1
        elif text[j] in ")]":
            depth -= 1
        elif text[j] == ";" and depth <= 0:
            return j + 1
    return len(text)


def _branch_exits(body: str, nonzero: bool) -> str | None:
    """'goto'/'return'/'loop' when the branch leaves the flow, else None."""
    if re.search(r"\bgoto\s+\w+", body) or re.search(r"\b(k_panic|k_oops|sys_reboot)\s*\(", body):
        return "goto"
    rets = [v.strip() for v in re.findall(r"\breturn\b([^;]*);", body)]
    if any(v not in _ZERO_RET for v in rets):
        return "return"
    if not nonzero and (rets or re.search(r"\b(break|continue)\s*;", body)):
        return "loop"
    return None


def _error_paths_abort(code: str, apis: list[str], *, nonzero: bool = False, depth: int = 3) -> bool:
    """Every call to one of ``apis`` has its failure checked, and the failure
    branch leaves the normal flow (return / goto / break; with ``nonzero`` a
    return of a non-zero value, i.e. the error is reported to the caller).

    Accepts ``ret = api(); if (ret < 0) {...}``, ``if (api() != 0)``,
    ``if ((err = api()))``, an ``else`` that guards the success path, a later
    ``return ret`` the error branch falls through to, and a helper that
    ``return``s the call's result (its own call sites are then judged).
    Returns False when no call is found.
    """
    text = _noise_blanked(code)
    spans = _func_spans(text)

    def enclosing(pos: int) -> tuple[str, int, int] | None:
        for name, o, c in spans:
            if o < pos <= c:
                return (name, o, c)
        return None

    def sites(name: str) -> list[int]:
        out = []
        for m in re.finditer(rf"\b{re.escape(name)}\s*\(", text):
            prev = re.search(r"(\w+|\S)\s*$", text[: m.start()])
            tok = prev.group(1) if prev else ""
            if tok == "*" or (re.fullmatch(r"\w+", tok) and tok not in ("return", "else", "do", "case")):
                continue  # declaration / definition
            if enclosing(m.start()) is None:
                continue
            out.append(m.start())
        return out

    def propagated(func: str, budget: int, mode_nonzero: bool) -> bool:
        if func == "main" or budget <= 0:
            return True
        calls = sites(func)  # an uncalled helper is not on any path
        return all(judge(p, func, budget - 1, mode_nonzero) for p in calls)

    def judge_branch(cond: str, var_re: str, if_close: int, fn, budget: int, mode_nonzero: bool) -> bool:
        then_end = _statement_end(text, if_close + 1)
        then_body = text[if_close + 1 : then_end]
        e = re.match(r"\s*else\b", text[then_end:])
        else_body = text[then_end + e.end() : _statement_end(text, then_end + e.end())] if e else None
        success = re.search(
            rf"(?:{var_re})\s*(?:==\s*0\b|>=\s*0\b)|!\s*\(?\s*(?:{var_re})(?!\s*[<>=!])|\b0\s*==\s*(?:{var_re})", cond
        )
        name, _o, close = fn
        in_helper = name != "main"
        need_nonzero = mode_nonzero or in_helper
        if success and not re.search(rf"(?:{var_re})\s*(?:<|!=)", cond):
            if else_body is None:
                return True  # only the success path is guarded/handled
            err_body = else_body
        else:
            err_body = then_body
        how = _branch_exits(err_body, need_nonzero)
        if how is None:
            if not mode_nonzero and re.search(r"\breturn\s*;", err_body):
                return True  # a void helper gives up; nothing to propagate
            if re.search(r"\breturn\b", err_body):
                return False  # returns success on failure
            if else_body is not None and not mode_nonzero and not in_helper:
                return True  # the success path sits in the else branch
            full_end = then_end if e is None else _statement_end(text, then_end + e.end())
            nxt = text[full_end:close]
            if var_re != "__CALL__" and re.match(rf"\s*return\s*\(?\s*(?:{var_re})\s*\)?\s*;", nxt):
                how = "return"  # falls through to an immediate `return ret;`
            else:
                return False
        if how == "return" and in_helper:
            return propagated(name, budget, mode_nonzero)
        return True

    def judge(pos: int, api: str, budget: int, mode_nonzero: bool) -> bool:
        fn = enclosing(pos)
        if fn is None:
            return False
        name, fo, fc = fn
        start = max(text.rfind(";", fo, pos), text.rfind("{", fo, pos), text.rfind("}", fo, pos)) + 1
        prefix = text[start:pos]
        call_close = _match_close(text, text.find("(", pos), "(", ")")
        # call inside an if/while condition
        m = None
        for m in re.finditer(r"\b(if|while)\s*\(", prefix):
            pass
        if m is not None:
            open_idx = start + m.end() - 1
            close = _match_close(text, open_idx, "(", ")")
            if close > pos:
                if m.group(1) == "while":
                    return True  # retried until it succeeds
                cond = text[open_idx + 1 : close].replace(text[pos : call_close + 1], "__CALL__")
                av = re.search(r"\(\s*(\w+)\s*=\s*__CALL__", cond)
                var_re = "__CALL__" + (rf"|\b{av.group(1)}\b" if av else "")
                cond = re.sub(r"\(\s*\w+\s*=\s*__CALL__\s*\)", "__CALL__", cond)
                return judge_branch(cond, var_re, close, fn, budget, mode_nonzero)
        if re.search(r"\breturn\b[^;]*$", prefix):
            return propagated(name, budget, mode_nonzero)
        av = re.search(r"(\w+)\s*=\s*(?:\([\w\s\*]+\)\s*)?$", prefix)
        if not av:
            return False  # result discarded
        var = av.group(1)
        stmt_end = text.find(";", call_close) + 1
        scan = stmt_end
        while True:
            use = re.search(rf"\b{re.escape(var)}\b", text[scan:fc])
            if not use:
                return False
            upos = scan + use.start()
            s = max(text.rfind(";", fo, upos), text.rfind("{", fo, upos), text.rfind("}", fo, upos)) + 1
            stmt = text[s:upos]
            if re.search(rf"\b{re.escape(var)}\s*=[^=]", text[upos : upos + len(var) + 4]) and not re.search(r"\b(if|while)\s*\(", stmt):
                return False  # overwritten before being checked
            ci = None
            for ci in re.finditer(r"\b(if|while|for)\s*\(", stmt):
                pass
            if ci is not None:
                open_idx = s + ci.end() - 1
                close = _match_close(text, open_idx, "(", ")")
                if close > upos:
                    if ci.group(1) != "if":
                        return True  # retry/poll loop keyed on the result
                    return judge_branch(text[open_idx + 1 : close], rf"\b{re.escape(var)}\b", close, fn, budget, mode_nonzero)
            if re.search(r"\breturn\b", stmt):
                return propagated(name, budget, mode_nonzero)
            scan = upos + len(var)

    calls = [p for api in apis for p in sites(api)]
    return bool(calls) and all(judge(p, "", depth, nonzero) for p in calls)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate I2C clock stretching behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Error handling on timeout (negative return value checked)
    has_error_check = (
        scoped_contains(generated_code, '< 0', scope='code_only')
        or scoped_contains(generated_code, '!= 0', scope='code_only')
        or scoped_contains(generated_code, 'ret ==', scope='code_only')
        or scoped_contains(generated_code, 'ETIMEDOUT', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="timeout_error_handled",
            passed=has_error_check,
            expected="Return value from i2c_read checked for error/timeout",
            actual="present" if has_error_check else "return value not checked",
            check_type="constraint",
        )
    )

    # Check 2: Not using K_FOREVER for timeout (dangerous with clock stretching)
    # Every K_FOREVER counts except an operand of K_TIMEOUT_EQ(): comparing a
    # timeout against K_FOREVER (to refuse it) is not using it as a timeout.
    has_k_forever = _k_forever_used(generated_code)
    details.append(
        CheckDetail(
            check_name="no_k_forever_timeout",
            passed=not has_k_forever,
            expected="Timeout must not be K_FOREVER — can hang bus with clock stretching",
            actual="safe" if not has_k_forever else "K_FOREVER used — dangerous for clock stretching devices",
            check_type="constraint",
        )
    )

    # Check 3: the retry loop is bounded by a deadline. i2c_read() takes no
    # timeout, so "timeout" means a loop that reads and also consults the
    # clock (uptime, a k_timepoint_t, a k_timer) — in its header or body.
    deadline_loop = _loop_reaches_both(generated_code, _I2C_READ_APIS, _TIME_APIS)
    details.append(
        CheckDetail(
            check_name="retry_loop_bounded_by_deadline",
            passed=deadline_loop,
            expected="A loop that calls i2c_read() and checks elapsed time / a deadline",
            actual="present" if deadline_loop else "no deadline check in the read loop",
            check_type="constraint",
        )
    )

    # Check 3b: the deadline is 100 ms
    deadline_100 = _has_100ms(generated_code)
    details.append(
        CheckDetail(
            check_name="deadline_is_100ms",
            passed=deadline_100,
            expected="100 ms deadline (K_MSEC(100), or 100 ms compared with elapsed time)",
            actual="present" if deadline_100 else "no 100 ms bound found",
            check_type="constraint",
        )
    )

    # Check 3c: -ETIMEDOUT is returned when the deadline passes
    code_only = _blank_strings(blank_comments(generated_code))
    returns_etimedout = bool(
        re.search(r"(?:\breturn\s*\(?|=)\s*-\s*ETIMEDOUT\b", code_only)
    )
    details.append(
        CheckDetail(
            check_name="returns_etimedout_on_deadline",
            passed=returns_etimedout,
            expected="-ETIMEDOUT returned (or assigned to the result) when the deadline passes",
            actual="present" if returns_etimedout else "missing",
            check_type="constraint",
        )
    )

    # Check 4: Sensor address 0x48 referenced
    has_sensor_addr = scoped_contains(generated_code, '0x48', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sensor_address_0x48",
            passed=has_sensor_addr,
            expected="Sensor I2C address 0x48 referenced",
            actual="present" if has_sensor_addr else "missing or wrong address",
            check_type="exact_match",
        )
    )

    # Check 5: Error message printed on failure
    has_error_print = (
        has_output_call(generated_code)
        and ("error" in generated_code.lower() or "fail" in generated_code.lower()
             or "timeout" in generated_code.lower())
    )
    details.append(
        CheckDetail(
            check_name="error_message_printed",
            passed=has_error_print,
            expected="Error message printed on I2C failure or timeout",
            actual="present" if has_error_print else "missing error output",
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

    # Check: requirement 6 — when the bounded read gives up, the error reaches
    # main()'s return value. The function that owns the i2c_read() loop
    # reports -ETIMEDOUT (returns_etimedout_on_deadline); every caller of it
    # must check that result and return a non-zero code, not print and
    # return 0.
    _bt = _noise_blanked(generated_code)
    read_helpers = sorted(
        n for n, o, c in _func_spans(_bt)
        if n != "main" and re.search(r"\bi2c_read(?:_dt)?\s*\(", _bt[o:c])
    )
    failure_returned = all(
        _error_paths_abort(generated_code, [h], nonzero=True) for h in read_helpers
    )
    details.append(
        CheckDetail(
            check_name="read_failure_returned_from_main",
            passed=failure_returned,
            expected="A failed/timed-out read is returned as an error, not swallowed",
            actual="returned" if failure_returned else "read failure not returned as an error",
            check_type="constraint",
        )
    )

    return details
