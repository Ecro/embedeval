"""Behavioral checks for I2C multi-register burst read."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow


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
    """Validate I2C burst read behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: device_is_ready() before I2C operations
    # Call flow, not file offsets: a read helper defined above main() that
    # main() only calls after its device_is_ready() check is in order.
    order_ok = ordered_in_call_flow(
        generated_code,
        ["device_is_ready"],
        ["i2c_burst_read", "i2c_write_read", "i2c_transfer"],
    )
    details.append(
        CheckDetail(
            check_name="ready_check_before_burst",
            passed=order_ok,
            expected="device_is_ready() before burst read operation",
            actual="correct order" if order_ok else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Error handling on burst read return value
    has_error_check = scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="burst_read_error_handling",
            passed=has_error_check,
            expected="Return value of burst read checked for errors",
            actual="present" if has_error_check else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Little-endian axis reconstruction (low byte | high byte shifted)
    # Correct: (raw[1] << 8) | raw[0], etc.
    # Judged on code (comments/strings blanked). Accepts Zephyr's
    # sys_get_le16()/sys_le16_to_cpu() and the shift-or idiom; a shift-or
    # pair with literal indices that puts the lower-addressed byte in the
    # high half (`(raw[0] << 8) | raw[1]`) is big-endian and fails.
    le_code = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', blank_comments(generated_code))
    has_shift_or = bool(re.search(r'<<\s*8', le_code)) and '|' in le_code
    be_pair = re.search(
        r'\b(\w+)\[\s*(\d+)\s*\]\s*\)?\s*<<\s*8\s*\)?\s*\|\s*\(?\s*(?:\(\s*\w+\s*\)\s*)?\1\[\s*(\d+)\s*\]',
        le_code,
    )
    be_pair_ok = not (be_pair and int(be_pair.group(2)) < int(be_pair.group(3)))
    has_little_endian = (has_shift_or and be_pair_ok) or bool(
        re.search(
            r'\b(?:sys_get_le16|sys_le16_to_cpu|le16_to_cpu|__bswap\w*|bswap\w*'
            r'|htole\w*|letoh\w*)\s*\(',
            le_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="little_endian_reconstruction",
            passed=has_little_endian,
            expected="16-bit values reconstructed little-endian (low byte first)",
            actual="present" if has_little_endian else "missing or wrong byte order",
            check_type="constraint",
        )
    )

    # Check 4: I2C address in valid 7-bit range
    addr_matches = re.findall(r"0x([0-9a-fA-F]{2})", generated_code)
    valid_addr = any(
        0x01 <= int(m, 16) <= 0x7F for m in addr_matches
    )
    details.append(
        CheckDetail(
            check_name="valid_i2c_address",
            passed=valid_addr,
            expected="I2C device address in valid 7-bit range (0x01-0x7F)",
            actual=f"addresses found: {['0x' + m for m in addr_matches]}",
            check_type="constraint",
        )
    )

    # Check 5: All 6 bytes used (three axes)
    has_three_axes = (
        (generated_code.count("raw[") >= 6 or generated_code.count("buf[") >= 6)
        or (scoped_contains(generated_code, 'x', scope='code_only') and scoped_contains(generated_code, 'y', scope='code_only') and scoped_contains(generated_code, 'z', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="three_axes_parsed",
            passed=has_three_axes,
            expected="All 6 bytes parsed into X, Y, Z axes",
            actual="present" if has_three_axes else "missing",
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

    # Check: "print error message and return on failure" — the failure branch
    # must leave before the (unfilled) buffer is parsed and printed.
    burst_error_aborts = _error_paths_abort(
        generated_code,
        ["i2c_burst_read", "i2c_burst_read_dt", "i2c_write_read", "i2c_write_read_dt"],
    )
    details.append(
        CheckDetail(
            check_name="burst_read_error_aborts",
            passed=burst_error_aborts,
            expected="Burst-read failure returns before parsing the data",
            actual="aborts on error" if burst_error_aborts else "parses data after a failed read",
            check_type="constraint",
        )
    )

    return details
