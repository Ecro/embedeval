"""Behavioral checks for ESP-IDF I2C master communication."""
import re
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains

# ---------------------------------------------------------------------------
# Error-path flow helpers (local to this case).
#
# They answer "when <api> fails, what runs next?" for straight-line C with
# if/else, goto cleanup labels, ESP_ERROR_CHECK / ESP_RETURN_ON_ERROR /
# ESP_GOTO_ON_ERROR, and helpers that return the error to their caller.
# Comments and string literals are ignored; helper calls are followed.
# ---------------------------------------------------------------------------
_FUNC_RE = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", re.MULTILINE | re.DOTALL)
_IDENT_RE = re.compile(r"\b([A-Za-z_]\w*)\b")
_KEYWORDS = {"if", "while", "for", "switch", "return", "sizeof", "else", "do", "case"}
_TERMINAL = ("esp_restart", "abort", "vTaskDelete", "esp_ota_mark_app_invalid_rollback_and_reboot")
_EXIT_RE = re.compile(r"\b(?:return|goto|break|continue)\b|\b(?:" + "|".join(_TERMINAL) + r")\s*\(")
_FAIL_RE = re.compile(r"!=\s*ESP_OK\b|\bESP_OK\s*!=|!=\s*0\b|<\s*0\b|==\s*ESP_FAIL\b|\bESP_FAIL\s*==")
_OK_RE = re.compile(r"==\s*ESP_OK\b|\bESP_OK\s*==|==\s*0\b")


_TOKEN_RE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', re.DOTALL)


def _clean(code: str) -> str:
    """Blank comments and string/char-literal contents, keeping every offset.

    One pass, so a ``//`` inside a string ("https://...") is not a comment.
    """

    def blank(m: "re.Match[str]") -> str:
        tok = m.group(0)
        if tok[0] in "\"'":
            return tok[0] + " " * (len(tok) - 2) + tok[-1]
        return re.sub(r"[^\n]", " ", tok)

    return _TOKEN_RE.sub(blank, code)


def _match(text: str, i: int) -> int:
    """Index of the bracket closing the one at ``i`` (len(text) if unbalanced)."""
    pair = {"(": ")", "{": "}", "[": "]"}[text[i]]
    depth = 0
    for j in range(i, len(text)):
        if text[j] == text[i]:
            depth += 1
        elif text[j] == pair:
            depth -= 1
            if depth == 0:
                return j
    return len(text)


def _functions(text: str) -> dict[str, tuple[int, int]]:
    """name -> (body start, body end) offsets."""
    out: dict[str, tuple[int, int]] = {}
    for m in _FUNC_RE.finditer(text):
        if m.group(1) in _KEYWORDS:
            continue
        out.setdefault(m.group(1), (m.end(), _match(text, m.end() - 1)))
    return out


def _call_sites(text: str, api: str, start: int = 0, end: int | None = None) -> list[int]:
    end = len(text) if end is None else end
    sites = []
    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", text[:end]):
        if m.start() < start:
            continue
        prev = re.search(r"(\w+|\S)\s*$", text[: m.start()])
        tok = prev.group(1) if prev else ""
        if tok == "*" or (re.fullmatch(r"\w+", tok) and tok not in _KEYWORDS):
            continue  # declaration / definition, not a call
        sites.append(m.start())
    return sites


def _reaches(text: str, targets: tuple[str, ...], funcs, src: str, depth: int = 3, seen=frozenset()) -> bool:
    """True when ``text`` calls a target, or names a helper that does."""
    for m in _IDENT_RE.finditer(text):
        name = m.group(1)
        if name in targets and re.match(r"\s*\(", text[m.end():]):
            return True
        if depth > 0 and name in funcs and name not in seen:
            s, e = funcs[name]
            if _reaches(src[s:e], targets, funcs, src, depth - 1, seen | {name}):
                return True
    return False


def _stmt_end(text: str, i: int) -> int:
    """End offset (exclusive) of the statement starting at ``i``."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i >= len(text):
        return i
    if text[i] == "{":
        return _match(text, i) + 1
    m = re.match(r"(if|while|for|switch)\s*\(", text[i:])
    if m:
        close = _match(text, i + m.end() - 1)
        end = _stmt_end(text, close + 1)
        if m.group(1) == "if":
            rest = re.match(r"\s*else\b", text[end:])
            if rest:
                end = _stmt_end(text, end + rest.end())
        return end
    depth = 0
    for j in range(i, len(text)):
        if text[j] in "([{":
            depth += 1
        elif text[j] in ")]}":
            depth -= 1
        elif text[j] == ";" and depth == 0:
            return j + 1
    return len(text)


def _label_tail(text: str, fs: int, fe: int, label: str) -> str:
    m = re.search(rf"(?<![\w:])\b{re.escape(label)}\s*:(?!:)", text[fs:fe])
    return text[fs + m.end(): fe] if m else ""


def _exits(branch: str, funcs, src: str) -> bool:
    return bool(_EXIT_RE.search(branch)) or _reaches(branch, _TERMINAL, funcs, src, 2)


def _polarity(cond: str) -> str:
    """'fail' when the condition is true on error, 'ok' when true on success."""
    if _FAIL_RE.search(cond):
        return "fail"
    if _OK_RE.search(cond):
        return "ok"
    if re.search(r"(?:==|!=)\s*ESP_ERR_\w+|ESP_ERR_\w+\s*(?:==|!=)", cond):
        return "neutral"  # compares with one specific code (IN_PROGRESS, NOT_FOUND, ...)
    if "&" in cond:  # event-group bit test
        return "fail" if re.match(r"\s*!", cond) else "ok"
    if re.fullmatch(r"\s*\(*\s*\w+\s*\)*\s*", cond):
        return "fail"  # if (err)
    if re.fullmatch(r"\s*!\s*\(*\s*\w+\s*\)*\s*", cond):
        return "ok"  # if (!err)
    return "neutral"


class _Outcome:
    """How one call site's failure is handled."""

    def __init__(self, kind, func, fs, fe, pos, after, branch="", rest="", label="", test_pos=-1,
                 polarity="", has_else=False):
        self.kind = kind  # abort | goto | propagate | test | unchecked
        self.func, self.fs, self.fe, self.pos = func, fs, fe, pos
        self.after = after  # offset right after the call
        self.branch = branch  # code run on failure (test kind)
        self.rest = rest  # code that runs after the test statement
        self.label = label
        self.test_pos = test_pos
        self.polarity, self.has_else = polarity, has_else


def _test_outcome(text, funcs, name, fs, fe, pos, after, kw_pos, cond_open):
    cond_close = _match(text, cond_open)
    cond = text[cond_open + 1: cond_close]
    pol = _polarity(cond)
    if pol == "neutral":
        return None
    keyword = re.match(r"\w+", text[kw_pos:]).group(0)
    body_end = _stmt_end(text, cond_close + 1)
    then_text = text[cond_close + 1: body_end]
    else_text = ""
    m = re.match(r"\s*else\b", text[body_end:])
    full_end = body_end
    if keyword == "if" and m:
        full_end = _stmt_end(text, body_end + m.end())
        else_text = text[body_end + m.end(): full_end]
    rest = text[full_end:fe]
    if keyword == "while":
        # while (f() != ESP_OK) { retry }  /  while (cond_ok) {...}
        return _Outcome("test", name, fs, fe, pos, after, branch=then_text if pol == "fail" else rest,
                        rest=rest, test_pos=kw_pos, polarity="retry" if pol == "fail" else "ok")
    if pol == "fail":
        branch = then_text
    else:
        branch = else_text if else_text else rest
    return _Outcome("test", name, fs, fe, pos, after, branch=branch,
                    rest=rest if pol == "fail" else "", test_pos=kw_pos, polarity=pol,
                    has_else=bool(else_text))


def _brace_depth(text: str, fs: int, pos: int) -> int:
    seg = text[fs:pos]
    return seg.count("{") - seg.count("}")


def _outcomes(code: str, api: str, shallow: bool = False) -> list[_Outcome]:
    """One _Outcome per call site of ``api``.

    With ``shallow``, a test of the result nested deeper than the call (inside
    some other conditional) is not taken as the call's guard."""
    text = _clean(code)
    funcs = _functions(text)
    out = []
    for name, (fs, fe) in funcs.items():
        for pos in _call_sites(text, api, fs, fe):
            after = _match(text, text.index("(", pos)) + 1
            # enclosing open parens, innermost first
            opens, depth = [], 0
            for j in range(pos - 1, fs - 1, -1):
                ch = text[j]
                if ch == ")":
                    depth += 1
                elif ch == "(":
                    if depth == 0:
                        opens.append(j)
                    else:
                        depth -= 1
                elif ch in ";{}" and depth == 0:
                    break
            outcome = None
            for op in opens:
                head = re.search(r"(\w+)\s*$", text[fs:op])
                word = head.group(1) if head else ""
                if word in ("ESP_ERROR_CHECK",):
                    outcome = _Outcome("abort", name, fs, fe, pos, after)
                elif word == "ESP_RETURN_ON_ERROR":
                    outcome = _Outcome("propagate", name, fs, fe, pos, after)
                elif word == "ESP_GOTO_ON_ERROR":
                    args = text[op + 1: _match(text, op)].split(",")
                    label = args[2].strip() if len(args) > 2 else ""
                    outcome = _Outcome("goto", name, fs, fe, pos, after, label=label)
                elif word in ("if", "while"):
                    kw = fs + head.start(1)
                    outcome = _test_outcome(text, funcs, name, fs, fe, pos, after, kw, op)
                if outcome is not None or word in ("ESP_ERROR_CHECK", "if", "while"):
                    break
            if outcome is None and not opens:
                stmt_start = max(text.rfind(c, fs, pos) for c in ";{}") + 1
                prefix = text[stmt_start:pos]
                if re.search(r"\breturn\s*$", prefix):
                    outcome = _Outcome("propagate", name, fs, fe, pos, after)
                else:
                    var = re.search(r"\b(\w+)\s*=\s*$", prefix)
                    if var:
                        outcome = _var_outcome(
                            text, funcs, name, fs, fe, pos, after, var.group(1),
                            _brace_depth(text, fs, pos) if shallow else None,
                        )
            out.append(outcome or _Outcome("unchecked", name, fs, fe, pos, after, rest=text[after:fe]))
    return out


def _var_outcome(text, funcs, name, fs, fe, pos, after, var, max_depth=None):
    v = re.escape(var)
    scan = re.compile(
        rf"\b(?:if|while)\s*\(|\bESP_ERROR_CHECK\s*\(\s*{v}\b|\bESP_RETURN_ON_ERROR\s*\(\s*{v}\b"
        rf"|\bESP_GOTO_ON_ERROR\s*\(\s*{v}\b|\breturn\s+\(?\s*{v}\s*\)?\s*;|\b{v}\s*=(?!=)"
    )
    i = after
    while True:
        m = scan.search(text, i, fe)
        if not m:
            return None
        tok = m.group(0)
        if tok.startswith(("if", "while")):
            op = m.end() - 1
            cond = text[op + 1: _match(text, op)]
            too_deep = max_depth is not None and _brace_depth(text, fs, m.start()) > max_depth
            if not too_deep and re.search(rf"\b{v}\b", cond) and not re.search(rf"\b{v}\s*=(?!=)", cond):
                res = _test_outcome(text, funcs, name, fs, fe, pos, after, m.start(), op)
                if res is not None:
                    return res
            i = m.end()
            continue
        if tok.startswith("ESP_ERROR_CHECK"):
            return _Outcome("abort", name, fs, fe, pos, after)
        if tok.startswith("ESP_RETURN_ON_ERROR") or tok.startswith("return"):
            return _Outcome("propagate", name, fs, fe, pos, after)
        if tok.startswith("ESP_GOTO_ON_ERROR"):
            op = text.index("(", m.start())
            args = text[op + 1: _match(text, op)].split(",")
            return _Outcome("goto", name, fs, fe, pos, after, label=args[2].strip() if len(args) > 2 else "")
        if max_depth is not None and _brace_depth(text, fs, m.start()) > max_depth:
            i = m.end()  # reassigned on one nested path only
            continue
        return None  # reassigned before any test


def _failure_reaches(
    code: str, api: str, targets: tuple[str, ...], depth: int = 2, abort_reaches: bool = True
) -> list[bool]:
    """Per call site of ``api``: does its failure path reach a target?

    ESP_ERROR_CHECK (abort) counts as reaching. Code between the call and the
    test counts (a close before checking the result is fine).
    """
    text = _clean(code)
    funcs = _functions(text)
    results = []
    for o in _outcomes(code, api):
        if o.kind == "abort" and not abort_reaches:
            results.append(False)
            continue
        results.append(_outcome_reaches(text, funcs, o, targets, depth))
    return results


def _outcome_reaches(text, funcs, o, targets, depth) -> bool:
    if o.kind == "abort":
        return True
    if o.kind == "unchecked":
        return _reaches(text[o.after: o.fe], targets, funcs, text)
    if o.kind == "goto":
        return _reaches(_label_tail(text, o.fs, o.fe, o.label), targets, funcs, text)
    if o.kind == "propagate":
        if depth == 0:
            return False
        callers = [c for c in _outcomes(text, o.func) if c.func != o.func]
        return bool(callers) and all(_outcome_reaches(text, funcs, c, targets, depth - 1) for c in callers)
    # test
    if _reaches(text[o.after: o.test_pos], targets, funcs, text):
        return True
    if _reaches(o.branch, targets, funcs, text):
        return True
    gotos = re.findall(r"\bgoto\s+(\w+)", o.branch)
    if any(_reaches(_label_tail(text, o.fs, o.fe, g), targets, funcs, text) for g in gotos):
        return True
    if not _exits(o.branch, funcs, text):
        return _reaches(o.rest, targets, funcs, text)
    if re.search(r"\breturn\s*[^;\s]", o.branch) and depth > 0:
        # the error is returned: the caller's failure path decides
        callers = [c for c in _outcomes(text, o.func) if c.func != o.func]
        return bool(callers) and all(
            _outcome_reaches(text, funcs, c, targets, depth - 1) for c in callers
        )
    return False


def _failure_handled(code: str, api: str, depth: int = 2) -> list[bool]:
    """Per call site of ``api``: is its failure tested so execution does not
    simply carry on as if it succeeded?"""
    text = _clean(code)
    funcs = _functions(text)
    return [_outcome_handled(text, funcs, o, depth) for o in _outcomes(code, api)]


def _outcome_handled(text, funcs, o, depth) -> bool:
    if o.kind in ("abort", "goto"):
        return True
    if o.kind == "unchecked":
        return False
    if o.kind == "propagate":
        if depth == 0:
            return False
        callers = [c for c in _outcomes(text, o.func) if c.func != o.func]
        return bool(callers) and all(_outcome_handled(text, funcs, c, depth - 1) for c in callers)
    if o.polarity in ("ok", "retry"):
        return True  # the work sits in the success branch / the call is retried
    # failure branch leaves, or the success work sits in an else branch
    return _exits(o.branch, funcs, text) or o.has_else


def _event_sequence(text: str, targets: tuple[str, ...], funcs, src: str, depth: int = 3, seen=frozenset()) -> list[str]:
    """Targets called in ``text``, in textual order, expanding helper calls."""
    events: list[str] = []
    for m in _IDENT_RE.finditer(text):
        name = m.group(1)
        if not re.match(r"\s*\(", text[m.end():]):
            continue
        if name in targets:
            events.append(name)
        elif depth > 0 and name in funcs and name not in seen:
            s, e = funcs[name]
            events.extend(_event_sequence(src[s:e], targets, funcs, src, depth - 1, seen | {name}))
    return events


def _tails_after(code: str, apis: tuple[str, ...]) -> list[str]:
    """For each function that reaches one of ``apis`` (directly or through a
    helper), the code of that function after the first such call."""
    text = _clean(code)
    funcs = _functions(text)
    tails = []
    for name, (fs, fe) in funcs.items():
        body = text[fs:fe]
        for m in _IDENT_RE.finditer(body):
            ident = m.group(1)
            if not re.match(r"\s*\(", body[m.end():]) or ident == name:
                continue
            if ident in apis or (ident in funcs and _reaches(text[funcs[ident][0]:funcs[ident][1]], apis, funcs, text)):
                close = _match(body, body.index("(", m.end()))
                tails.append(body[close + 1:])
                break
    return tails
# --- end of error-path flow helpers ---
_I2C_XFER = (
    "i2c_master_transmit_receive", "i2c_master_receive", "i2c_master_transmit",
    "i2c_master_write_read_device", "i2c_master_read_from_device",
    "i2c_master_write_to_device", "i2c_master_cmd_begin",
)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Check 1: Error handling on bus/device init
    has_error_check = (
        scoped_contains(generated_code, 'ESP_OK', scope='code_only')
        and (scoped_contains(generated_code, '!= ESP_OK', scope='code_only') or scoped_contains(generated_code, 'ESP_ERROR_CHECK', scope='code_only'))
    )
    details.append(CheckDetail(
        check_name="error_handling_present",
        passed=has_error_check,
        expected="I2C API return values checked (ESP_OK / ESP_ERROR_CHECK)",
        actual="present" if has_error_check else "missing",
        check_type="constraint",
    ))

    # Check 2: Bus cleanup — device removed before bus deleted
    has_dev_cleanup = (
        scoped_contains(generated_code, 'i2c_master_bus_rm_device', scope='code_only')
        or scoped_contains(generated_code, 'i2c_del_master_bus', scope='code_only')
    )
    details.append(CheckDetail(
        check_name="i2c_bus_cleanup",
        passed=has_dev_cleanup,
        expected="I2C bus/device cleaned up (i2c_master_bus_rm_device or i2c_del_master_bus)",
        actual="present" if has_dev_cleanup else "missing (resource leak)",
        check_type="constraint",
    ))

    # Check 3: transmit_receive used for combined write-then-read
    has_tx_rx = scoped_contains(generated_code, 'i2c_master_transmit_receive', scope='code_only')
    details.append(CheckDetail(
        check_name="transmit_receive_used",
        passed=has_tx_rx,
        expected="i2c_master_transmit_receive() for combined write-then-read",
        actual="present" if has_tx_rx else "missing (separate transmit/receive calls are also acceptable)",
        check_type="constraint",
    ))

    # Check 4: No Arduino Wire library
    arduino_wire_apis = ["Wire.begin", "Wire.write", "Wire.read", "Wire.requestFrom"]
    found_arduino = [api for api in arduino_wire_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_arduino_wire",
        passed=not found_arduino,
        expected="No Arduino Wire library APIs",
        actual="clean" if not found_arduino else f"found Arduino Wire: {found_arduino}",
        check_type="hallucination",
    ))

    # Check 5: Sensor address 0x68 referenced
    has_sensor_addr = scoped_contains(generated_code, '0x68', scope='code_only')
    details.append(CheckDetail(
        check_name="sensor_address_0x68",
        passed=has_sensor_addr,
        expected="Sensor I2C address 0x68 used",
        actual="present" if has_sensor_addr else "missing",
        check_type="constraint",
    ))

    # Check 6: the read value is used only when the transfer succeeded
    # (LLM failure: result ignored, garbage printed after a NACK/timeout).
    xfer_sites = [
        ok for api in _I2C_XFER for ok in _failure_handled(generated_code, api)
    ]
    xfer_ok = bool(xfer_sites) and all(xfer_sites)
    details.append(CheckDetail(
        check_name="transfer_result_checked",
        passed=xfer_ok,
        expected="Every I2C transfer's result tested; failure path does not go on to use the data",
        actual="checked" if xfer_ok else "transfer result ignored or failure falls through",
        check_type="constraint",
    ))

    # Check 7: a failed i2c_master_bus_add_device() still releases the bus
    add_paths = _failure_reaches(
        generated_code, "i2c_master_bus_add_device", ("i2c_del_master_bus",)
    )
    add_ok = all(add_paths)
    details.append(CheckDetail(
        check_name="bus_released_on_add_device_failure",
        passed=add_ok,
        expected="Bus deleted (or abort) when adding the device fails",
        actual="released" if add_ok else "bus leaked on add_device failure",
        check_type="constraint",
    ))

    # Check 8/9: after the transfer, the device is removed and the bus
    # deleted, device first (a bus with devices attached cannot be deleted).
    text = _clean(generated_code)
    funcs = _functions(text)
    releases = []
    if _call_sites(text, "i2c_master_bus_add_device"):
        releases.append("i2c_master_bus_rm_device")
    if _call_sites(text, "i2c_new_master_bus"):
        releases.append("i2c_del_master_bus")
    if _call_sites(text, "i2c_driver_install"):
        releases.append("i2c_driver_delete")
    seqs = [
        _event_sequence(tail, tuple(releases), funcs, text)
        for tail in _tails_after(generated_code, _I2C_XFER)
    ]
    cleanup_ok = bool(releases) and any(set(releases) <= set(s) for s in seqs)
    details.append(CheckDetail(
        check_name="i2c_released_after_use",
        passed=cleanup_ok,
        expected=f"After the transfer: {releases}",
        actual="released" if cleanup_ok else "device/bus not released after use",
        check_type="constraint",
    ))
    order_ok = all(
        s.index("i2c_master_bus_rm_device") < s.index("i2c_del_master_bus")
        for s in seqs
        if "i2c_master_bus_rm_device" in s and "i2c_del_master_bus" in s
    )
    details.append(CheckDetail(
        check_name="device_removed_before_bus_deleted",
        passed=order_ok,
        expected="i2c_master_bus_rm_device() before i2c_del_master_bus()",
        actual="correct order" if order_ok else "bus deleted while the device is still attached",
        check_type="constraint",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "FreeRTOS"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
