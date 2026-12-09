"""Behavioral checks for I2C target (slave) mode implementation."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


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
    """Validate I2C target mode behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: write_requested callback implemented
    has_write_requested = scoped_contains(generated_code, 'write_requested', scope='code_only')
    details.append(
        CheckDetail(
            check_name="write_requested_callback",
            passed=has_write_requested,
            expected="write_requested callback implemented",
            actual="present" if has_write_requested else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: read_requested callback implemented
    has_read_requested = scoped_contains(generated_code, 'read_requested', scope='code_only')
    details.append(
        CheckDetail(
            check_name="read_requested_callback",
            passed=has_read_requested,
            expected="read_requested callback implemented",
            actual="present" if has_read_requested else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: write_received callback implemented
    has_write_received = scoped_contains(generated_code, 'write_received', scope='code_only')
    details.append(
        CheckDetail(
            check_name="write_received_callback",
            passed=has_write_received,
            expected="write_received callback implemented",
            actual="present" if has_write_received else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: read_processed callback implemented
    has_read_processed = scoped_contains(generated_code, 'read_processed', scope='code_only')
    details.append(
        CheckDetail(
            check_name="read_processed_callback",
            passed=has_read_processed,
            expected="read_processed callback implemented",
            actual="present" if has_read_processed else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: All 4 callbacks present (composite check)
    all_four_callbacks = (
        has_write_requested
        and has_read_requested
        and has_write_received
        and has_read_processed
    )
    details.append(
        CheckDetail(
            check_name="all_four_callbacks_implemented",
            passed=all_four_callbacks,
            expected="All 4 i2c_target_callbacks implemented",
            actual="all present" if all_four_callbacks else "one or more callbacks missing",
            check_type="constraint",
        )
    )

    # Check 6: Target registered with valid address (0x55 or any 7-bit address)
    has_address = scoped_contains(generated_code, '0x55', scope='code_only') or scoped_contains(generated_code, 'TARGET_ADDR', scope='code_only') or scoped_contains(generated_code, '.address', scope='code_only')
    details.append(
        CheckDetail(
            check_name="target_address_set",
            passed=has_address,
            expected="Target address configured in i2c_target_config",
            actual="present" if has_address else "missing",
            check_type="constraint",
        )
    )

    # Check 7: device_is_ready must appear before i2c_target_register (ordering)
    pos_ready = find_in_code(generated_code, "device_is_ready")
    pos_register = find_in_code(generated_code, "i2c_target_register")
    ready_before_register = (
        pos_ready != -1 and pos_register != -1 and pos_ready < pos_register
    )
    details.append(
        CheckDetail(
            check_name="device_ready_before_register",
            passed=ready_before_register,
            expected="device_is_ready called before i2c_target_register",
            actual=(
                "correct order"
                if ready_before_register
                else (
                    "device_is_ready missing"
                    if pos_ready == -1
                    else "i2c_target_register missing"
                    if pos_register == -1
                    else "device_is_ready called after i2c_target_register"
                )
            ),
            check_type="ordering",
        )
    )

    # Check 8: i2c_target_register return value must be error-checked
    error_checked = False
    if pos_register != -1:
        window = generated_code[pos_register : pos_register + 150]
        error_checked = any(
            marker in window
            for marker in ("< 0", "!= 0", "if (ret", "if (err")
        )
    details.append(
        CheckDetail(
            check_name="i2c_target_register_error_checked",
            passed=error_checked,
            expected="i2c_target_register return value checked for error",
            actual="error check present" if error_checked else "return value not checked",
            check_type="constraint",
        )
    )

    # Check 9: must NOT use deprecated slave API
    deprecated_apis = ["i2c_slave_register", "i2c_slave_callbacks", "i2c_slave_config"]
    deprecated_found = [api for api in deprecated_apis if api in generated_code]
    no_deprecated = len(deprecated_found) == 0
    details.append(
        CheckDetail(
            check_name="no_deprecated_slave_api",
            passed=no_deprecated,
            expected="No deprecated i2c_slave_* APIs used",
            actual=(
                "no deprecated APIs"
                if no_deprecated
                else f"deprecated APIs found: {', '.join(deprecated_found)}"
            ),
            check_type="constraint",
        )
    )

    # Check 10: all 4 callback fields assigned in i2c_target_callbacks struct
    required_fields = [
        ".write_requested",
        ".read_requested",
        ".write_received",
        ".read_processed",
    ]
    missing_fields = [
        field for field in required_fields
        if not re.search(rf"{re.escape(field)}\s*=", generated_code)
    ]
    callbacks_in_struct = len(missing_fields) == 0
    details.append(
        CheckDetail(
            check_name="callbacks_assigned_in_struct",
            passed=callbacks_in_struct,
            expected="All 4 callback fields assigned in i2c_target_callbacks struct",
            actual=(
                "all 4 fields assigned"
                if callbacks_in_struct
                else f"missing fields: {', '.join(missing_fields)}"
            ),
            check_type="structural",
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

    # Check: "Print 'I2C target registered' after successful registration" —
    # a failed i2c_target_register() must not fall through to the success
    # path (return/goto, or the success print guarded by the check).
    register_error_aborts = _error_paths_abort(
        generated_code, ["i2c_target_register"]
    )
    details.append(
        CheckDetail(
            check_name="register_error_aborts",
            passed=register_error_aborts,
            expected="i2c_target_register() failure does not reach the 'registered' path",
            actual="aborts on error" if register_error_aborts else "reports success after a failed registration",
            check_type="constraint",
        )
    )

    return details
