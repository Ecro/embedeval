"""Behavioral checks for I2C bus scan."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import function_bodies
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


_OUTPUT_CALL = re.compile(r"\b(?:printk|printf|LOG_INF|LOG_WRN|LOG_ERR|LOG_DBG)\s*\(")


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _balanced(code: str, open_pos: int, open_ch: str, close_ch: str) -> int:
    """Offset of the bracket closing the one at ``open_pos`` (or len(code))."""
    depth = 0
    for i in range(open_pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _output_args(code: str, start: int = 0, end: int | None = None) -> list[str]:
    """Argument text of every output call between ``start`` and ``end``."""
    args = []
    for match in _OUTPUT_CALL.finditer(code, start, len(code) if end is None else end):
        args.append(code[match.end() : _balanced(code, match.end() - 1, "(", ")")])
    return args


def _count_printed_after_scan(code: str) -> bool:
    """True when a counter bumped in the probe loop is printed after it."""
    for loop in re.finditer(r"\b(?:for|while)\s*\(", code):
        header_end = _balanced(code, loop.end() - 1, "(", ")")
        brace = header_end + 1
        while brace < len(code) and code[brace].isspace():
            brace += 1
        if brace >= len(code) or code[brace] != "{":
            continue
        body_end = _balanced(code, brace, "{", "}")
        body = code[brace:body_end]
        if not re.search(r"\bi2c_(?:write|read|transfer|write_read)\s*\(", body):
            continue
        counters = set(re.findall(r"\b(\w+)\s*(?:\+\+|\+=\s*1\b)", body))
        counters |= set(re.findall(r"\+\+\s*(\w+)", body))
        for var in counters:
            word = re.compile(rf"\b{re.escape(var)}\b")
            if any(word.search(a) for a in _output_args(code, body_end)):
                return True
            # Scan helper returning the count: its caller prints the result.
            func = None
            for name, fbody in function_bodies(code):
                if body in fbody:
                    func = name
            if func and re.search(rf"\breturn\s+{re.escape(var)}\s*;", code[body_end:]):
                holders = set(re.findall(rf"\b(\w+)\s*=\s*{re.escape(func)}\s*\(", code))
                for args in _output_args(code):
                    if re.search(rf"\b{re.escape(func)}\s*\(", args) or any(
                        re.search(rf"\b{re.escape(h)}\b", args) for h in holders
                    ):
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


# --- probe loop must not stop on a NACK (spi-i2c-005) ---
_PROBE_APIS = ("i2c_write", "i2c_write_dt", "i2c_read", "i2c_read_dt", "i2c_transfer")


def _probe_loop_stops_on_nack(code: str) -> bool | None:
    """True when the scan loop leaves (break/return/goto) on a failed probe.

    Only exits under an ``if`` that tests the probe result count; an exit for
    an unrelated reason (a full result array) is left alone. None when no
    loop reaching a probe call is found.
    """
    text = _noise_blanked(code)
    spans = {n: (o, c) for n, o, c in _func_spans(text)}
    probe_re = re.compile(rf"\b(?:{'|'.join(_PROBE_APIS)})\s*\(")
    helpers = {n for n, (o, c) in spans.items() if n != "main" and probe_re.search(text[o:c])}
    found_loop = False
    for m in re.finditer(r"\b(for|while)\s*\(", text):
        close = _match_close(text, m.end() - 1, "(", ")")
        end = _statement_end(text, close + 1)
        body = text[close + 1 : end]
        direct = probe_re.search(body)
        via = [h for h in helpers if re.search(rf"\b{re.escape(h)}\s*\(", body)]
        if not direct and not via:
            continue
        found_loop = True
        names = [re.escape(h) for h in via]
        for a in re.finditer(r"(\w+)\s*=\s*(\w+)\s*\(", body):
            if a.group(2) in _PROBE_APIS or a.group(2) in via:
                names.append(re.escape(a.group(1)))
        result = rf"\b(?:{'|'.join(names + list(_PROBE_APIS))})\b"
        for x in re.finditer(r"\bbreak\s*;|\breturn\b|\bgoto\b", body):
            covering = [
                i for i in re.finditer(r"\bif\s*\(", body)
                if i.start() < x.start() and _statement_end(body, i.start()) > x.start()
            ]
            if not covering:
                continue
            i = covering[-1]  # innermost if decides why we leave
            c2 = _match_close(body, i.end() - 1, "(", ")")
            if not re.search(result, body[i.end() : c2]):
                continue
            # a break inside a nested loop/switch of this if is not ours
            if x.group(0).startswith("break") and re.search(
                r"\b(for|while|switch|do)\b", body[c2 + 1 : x.start()]
            ):
                continue
            return True
    return False if found_loop else None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate I2C bus scan behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: device_is_ready() before scan loop
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    loop_match = re.search(r'\bfor\s*\(', generated_code)
    loop_pos = loop_match.start() if loop_match else -1
    ready_pos = find_in_code(generated_code, "device_is_ready")
    order_ok = (
        has_ready
        and ready_pos != -1
        and loop_pos != -1
        and ready_pos < loop_pos
    )
    details.append(
        CheckDetail(
            check_name="ready_check_before_scan",
            passed=order_ok,
            expected="device_is_ready() before scan loop",
            actual="correct order" if order_ok else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Reserved low addresses (0x00-0x07) not scanned
    # Scan must start at 0x08 or higher — catch patterns like addr = 0; addr < 0x78
    starts_at_zero = bool(
        re.search(r"=\s*0[xX]?0*[0-7]\b", generated_code)
        and not re.search(r"=\s*0[xX]0*8", generated_code)
        and re.search(r"for.*addr.*=.*0[^x]|for.*=\s*0\b", generated_code)
    )
    # Positive check: lower bound is 0x08 or a named constant near it
    has_valid_lower = bool(
        re.search(r"0[xX]0*8", generated_code)
        or scoped_contains(generated_code, 'SCAN_ADDR_MIN', scope='code_only')
        or scoped_contains(generated_code, 'ADDR_MIN', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reserved_low_addresses_skipped",
            passed=has_valid_lower and not starts_at_zero,
            expected="Scan starts at 0x08, skipping reserved 0x00-0x07",
            actual="correct" if (has_valid_lower and not starts_at_zero) else "scanning reserved range",
            check_type="constraint",
        )
    )

    # Check 3: Reserved high addresses (0x78-0x7F) not scanned
    has_valid_upper = bool(
        re.search(r"0[xX]7[Ff]|0[xX]77", generated_code)
        or scoped_contains(generated_code, 'SCAN_ADDR_MAX', scope='code_only')
        or scoped_contains(generated_code, 'ADDR_MAX', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reserved_high_addresses_skipped",
            passed=has_valid_upper,
            expected="Scan ends at 0x77, skipping reserved 0x78-0x7F",
            actual="present" if has_valid_upper else "missing - may scan reserved range",
            check_type="constraint",
        )
    )

    # Check 4: ACK check distinguishes found from not-found
    has_ack_check = (
        scoped_contains(generated_code, '== 0', scope='code_only')
        or scoped_contains(generated_code, 'ret == 0', scope='code_only')
        or scoped_contains(generated_code, '!ret', scope='code_only')
        or scoped_contains(generated_code, 'rc == 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="ack_check_on_probe",
            passed=has_ack_check,
            expected="Return value == 0 used to detect device ACK",
            actual="present" if has_ack_check else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Found device count reported
    # A counter incremented inside the scan loop must be passed to an output
    # call (printk/printf/LOG_*) after that loop -- or returned by the scan
    # function and printed by its caller. The old check (any "found|count|
    # device" text plus any printk) failed printf and passed answers that
    # never printed the total.
    has_count = _count_printed_after_scan(_blank_noise(generated_code))
    details.append(
        CheckDetail(
            check_name="found_count_reported",
            passed=has_count,
            expected="Number of found devices printed after scan",
            actual="present" if has_count else "missing",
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

    # Check: "If i2c_write() returns a negative value, no device at that
    # address; continue scanning" — a NACK must not end the scan.
    stops_on_nack = _probe_loop_stops_on_nack(generated_code)
    details.append(
        CheckDetail(
            check_name="scan_continues_after_nack",
            passed=stops_on_nack is False,
            expected="A failed probe moves on to the next address",
            actual=(
                "scan stops on a failed probe" if stops_on_nack
                else "no probe loop found" if stops_on_nack is None
                else "continues"
            ),
            check_type="constraint",
        )
    )

    return details
