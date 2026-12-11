"""Behavioral checks for SPI flash write and read verify."""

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


# --- SPI flash transfer sequence (spi-i2c-004) ---
_XFER_RE = re.compile(r"\b(spi_write|spi_transceive|spi_write_dt|spi_transceive_dt|spi_read|spi_read_dt)\s*\(")
_FLASH_CMDS = {"wren": 0x06, "program": 0x02, "rdsr": 0x05, "read": 0x03}


def _int_literal(tok: str) -> int | None:
    m = re.fullmatch(r"\(?\s*(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\s*\)?", tok.strip())
    return int(m.group(1), 0) if m else None


def _named_ints(text: str) -> dict[str, int]:
    """#define / const / enum names with an integer value."""
    out: dict[str, int] = {}
    for m in re.finditer(r"#define\s+(\w+)[ \t]+([^\n]+)", text):
        v = _int_literal(m.group(2))
        if v is not None:
            out[m.group(1)] = v
    for m in re.finditer(r"\bconst\s+(?:uint8_t|unsigned\s+char|int|uint\w*)\s+(\w+)\s*=\s*([^;,]+)[;,]", text):
        v = _int_literal(m.group(2))
        if v is not None:
            out[m.group(1)] = v
    for m in re.finditer(r"\b(\w+)\s*=\s*(0[xX][0-9a-fA-F]+|\d+)[uU]?\s*[,}\n]", text):
        if m.group(1).isupper():
            out.setdefault(m.group(1), int(m.group(2), 0))
    return out


def _call_args(text: str, pos: int) -> str:
    open_idx = text.find("(", pos)
    return text[open_idx + 1 : _match_close(text, open_idx, "(", ")")]


def _closure_text(text: str, scopes: list[tuple[int, int]], seed: str) -> str:
    """Text reachable from ``seed`` through initialisers and member assignments."""
    seen: set[str] = set()
    pending = set(re.findall(r"\b[A-Za-z_]\w*\b", seed))
    acc = [seed]
    for _ in range(6):
        nxt: set[str] = set()
        for name in pending - seen:
            seen.add(name)
            for o, c in scopes:
                region = text[o:c]
                for m in re.finditer(rf"(?<![\.>\w]){re.escape(name)}\b\s*(?:\[[^\]]*\])*\s*=\s*", region):
                    end = _statement_end(region, m.end())
                    rhs = region[m.end() : end]
                    if not rhs.strip().startswith("="):
                        acc.append(rhs)
                        nxt |= set(re.findall(r"\b[A-Za-z_]\w*\b", rhs))
                for m in re.finditer(rf"(?<![\.>\w]){re.escape(name)}\b\s*(?:\.\w+|\[[^\]]*\])+\s*=\s*([^;=][^;]*);", region):
                    acc.append(m.group(1))
                    nxt |= set(re.findall(r"\b[A-Za-z_]\w*\b", m.group(1)))
                for m in re.finditer(rf"\b(?:memcpy|memset)\s*\(\s*&?\s*{re.escape(name)}\b([^;]*);", region):
                    acc.append(m.group(1))
        pending = nxt
    return "\n".join(acc)


def _classify(text: str, names: dict[str, int], closure: str) -> set[str]:
    values = {_int_literal(t) for t in re.findall(r"\b0[xX][0-9a-fA-F]+[uU]?\b", closure)}
    values |= {names[t] for t in re.findall(r"\b[A-Za-z_]\w*\b", closure) if t in names}
    return {k for k, v in _FLASH_CMDS.items() if v in values}


def _flash_transfers(code: str) -> list[set[str]]:
    """Command class of each SPI transfer, in the order main() reaches them."""
    text = _noise_blanked(code)
    names = _named_ints(text)
    spans = {n: (o, c) for n, o, c in _func_spans(text)}
    globals_scope, prev = [], 0
    for _n, o, c in sorted(_func_spans(text), key=lambda t: t[1]):
        globals_scope.append((prev, o))
        prev = c + 1
    globals_scope.append((prev, len(text)))
    events: list[set[str]] = []

    def classify(frames: list[tuple[str, int]]) -> set[str]:
        for fname, pos in reversed(frames):
            o, c = spans[fname]
            closure = _closure_text(text, [(o, c)] + globals_scope, _call_args(text, pos))
            kinds = _classify(text, names, closure)
            if kinds:
                return kinds
        return set()

    def walk(fname: str, frames: list[tuple[str, int]], budget: int) -> None:
        o, c = spans[fname]
        for m in re.finditer(r"\b(\w+)\s*\(", text[o:c]):
            pos = o + m.start()
            if _XFER_RE.match(text, pos):
                events.append(classify(frames + [(fname, pos)]))
            elif m.group(1) in spans and budget > 0 and m.group(1) not in {f for f, _ in frames} | {fname}:
                walk(m.group(1), frames + [(fname, pos)], budget - 1)

    if "main" in spans:
        walk("main", [], 4)
    return events


def _first(events: list[set[str]], kind: str, after: int = -1) -> int:
    return next((i for i, e in enumerate(events) if i > after and kind in e), -1)


def _wip_poll_polarity(code: str) -> bool | None:
    """True when the status poll waits while WIP (bit 0) is set and stops once
    it clears; False when it treats a set WIP bit as "ready"; None when no
    bit-0 test is found."""
    text = _noise_blanked(code)
    names = _named_ints(text)
    one = {n for n, v in names.items() if v == 1}
    for m in re.finditer(r"#define\s+(\w+)[ \t]+\(?\s*(?:BIT\s*\(\s*0\s*\)|1[uU]?\s*<<\s*0)\s*\)?", text):
        one.add(m.group(1))
    mask = r"(?:BIT\s*\(\s*0\s*\)|\(?\s*1[uU]?\s*<<\s*0\s*\)?|0[xX]0*1[uU]?\b|\b1[uU]?\b" + "".join(
        rf"|\b{re.escape(n)}\b" for n in one
    ) + ")"
    masked = rf"(?:[\w\]\)]\s*&\s*{mask}|{mask}\s*&\s*[\w\(])"
    # vars / helpers that carry the bit: busy = st & WIP; return (st & WIP) != 0;
    carriers: dict[str, bool] = {}  # name -> True when it is truthy while busy
    for m in re.finditer(rf"\b(\w+)\s*=\s*([^;]*{masked}[^;]*);", text):
        carriers[m.group(1)] = not _ready_form(m.group(2), masked)
    for name, o, c in _func_spans(text):
        r = re.search(rf"\breturn\b([^;]*{masked}[^;]*);", text[o:c])
        if r:
            carriers[name] = not _ready_form(r.group(1), masked)
    verdicts: list[bool] = []
    for m in re.finditer(r"\b(if|while)\s*\(", text):
        open_idx = m.end() - 1
        close = _match_close(text, open_idx, "(", ")")
        cond = text[open_idx + 1 : close]
        if re.search(masked, cond):
            ready = _ready_form(cond, masked)
        else:
            hit = next((n for n in carriers if re.search(rf"\b{re.escape(n)}\b", cond)), None)
            if hit is None:
                continue
            ready = carriers[hit] == _negated(cond, rf"\b{re.escape(hit)}\b")
        if m.group(1) == "while":  # loop condition: must keep looping while busy
            verdicts.append(not ready)
            continue
        body = text[close + 1 : _statement_end(text, close + 1)]
        exits_ready = bool(re.search(r"\breturn\s*\(?\s*0\s*\)?\s*;|\bbreak\s*;|=\s*(?:true|1)\s*;", body))
        waits = bool(re.search(r"\bcontinue\s*;|\b(?:k_sleep|k_msleep|k_usleep|k_busy_wait)\s*\(", body))
        if ready:
            if exits_ready:
                verdicts.append(True)
            elif waits:
                verdicts.append(False)
        else:
            if exits_ready and not waits:
                verdicts.append(False)
            elif waits or re.search(r"\breturn\s*-", body):
                verdicts.append(True)
    if not verdicts:
        return None
    return all(verdicts)


def _negated(cond: str, expr: str) -> bool:
    """True when ``expr`` is tested for zero (``!x``, ``x == 0``, ``0 == x``)."""
    return bool(
        re.search(rf"!\s*\(*\s*(?:\w+\s*(?:\[[^\]]*\])?\s*&\s*)?{expr}", cond)
        or re.search(rf"{expr}\s*\)*\s*==\s*(?:0[xX]?0*[uU]?|false)\b", cond)
        or re.search(rf"\b(?:0[uU]?|false)\s*==\s*\(*[^=]*{expr}", cond)
    )


def _ready_form(expr: str, masked: str) -> bool:
    return _negated(expr, masked) or bool(re.search(rf"!\s*\(\s*[^()]*{masked}", expr))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate SPI flash behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Write enable command present AND ordered before write operation
    wren_pos = max(find_in_code(generated_code, "WREN"), generated_code.lower().find("write_enable"))
    write_pos = max(find_in_code(generated_code, "spi_write"), find_in_code(generated_code, "spi_transceive"))
    has_wren_before = wren_pos != -1 and (write_pos == -1 or wren_pos < write_pos)
    details.append(
        CheckDetail(
            check_name="write_enable_before_write",
            passed=has_wren_before,
            expected="Write enable command (WREN/0x06) before write operation",
            actual="correct order" if has_wren_before else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Status register polling / busy-wait after write
    has_poll = any(
        p in generated_code
        for p in ["WIP", "RDSR", "wait_ready", "flash_wait", "busy"]
    )
    details.append(
        CheckDetail(
            check_name="busy_wait_between_write_read",
            passed=has_poll,
            expected="Status register poll / busy-wait after write",
            actual="present" if has_poll else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Verification comparison after read
    has_compare = (
        scoped_contains(generated_code, '==', scope='code_only')
        or scoped_contains(generated_code, '!=', scope='code_only')
        or scoped_contains(generated_code, 'memcmp', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="read_back_verification",
            passed=has_compare,
            expected="Read-back data compared to expected value",
            actual="present" if has_compare else "missing",
            check_type="constraint",
        )
    )

    # Check 4: device_is_ready() called
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() called before SPI operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Poll loop has upper bound (no infinite loop)
    has_bound = bool(
        re.search(r"for\s*\(.*<.*\)", generated_code)
        or re.search(r"while\s*\(.*<.*\)", generated_code)
        or re.search(r"POLL_MAX|MAX_POLL|MAX_RETRY|MAX_WAIT", generated_code)
        or re.search(r"i\s*<\s*\d+", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="poll_loop_bounded",
            passed=has_bound,
            expected="Polling loop has upper iteration bound",
            actual="present" if has_bound else "missing",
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

    # Checks 6-9 follow the SPI transfers main() reaches, in order, each
    # classified by the flash command its TX buffer carries (resolved through
    # buffer initialisers, #defines and helper arguments).
    transfers = _flash_transfers(generated_code)
    first_program = _first(transfers, "program")
    first_wren = _first(transfers, "wren")
    wren_ok = first_wren != -1 and (first_program == -1 or first_wren < first_program)
    details.append(
        CheckDetail(
            check_name="write_enable_sent_before_program",
            passed=wren_ok,
            expected="Write Enable (0x06) transfer issued before the Page Program (0x02) transfer",
            actual="WREN before program" if wren_ok else (
                "no WREN transfer reached" if first_wren == -1 else "WREN sent after the program command"
            ),
            check_type="ordering",
        )
    )

    first_rdsr = _first(transfers, "rdsr", first_program)
    first_read = _first(transfers, "read", first_program)
    poll_ok = first_rdsr != -1 and (first_read == -1 or first_rdsr < first_read)
    details.append(
        CheckDetail(
            check_name="status_polled_before_readback",
            passed=poll_ok,
            expected="Status register (0x05) polled after the write and before the read-back",
            actual="polled" if poll_ok else "read-back issued without waiting for WIP to clear",
            check_type="ordering",
        )
    )

    polarity = _wip_poll_polarity(generated_code)
    details.append(
        CheckDetail(
            check_name="wip_poll_waits_while_busy",
            passed=polarity is not False,
            expected="Poll keeps waiting while WIP (bit 0) is set and stops when it clears",
            actual="treats WIP=1 as ready" if polarity is False else "correct polarity",
            check_type="constraint",
        )
    )

    xfer_errors_abort = _error_paths_abort(
        generated_code,
        ["spi_write", "spi_transceive", "spi_write_dt", "spi_transceive_dt",
         "spi_read", "spi_read_dt"],
    )
    details.append(
        CheckDetail(
            check_name="spi_errors_abort_sequence",
            passed=xfer_errors_abort,
            expected="A failed spi_write/spi_transceive stops the write/verify sequence",
            actual="aborts on error" if xfer_errors_abort else "continues after a failed transfer",
            check_type="constraint",
        )
    )


    # Check 10: the WIP test reads the status byte, not the byte clocked in
    # while the 0x05 command went out (index 0 of a multi-byte RX buffer
    # that starts at the command).
    wip_bad = _wip_reads_command_slot(generated_code)
    details.append(
        CheckDetail(
            check_name="wip_bit_read_from_status_byte",
            passed=not wip_bad,
            expected="WIP bit taken from the byte received after the 0x05 command",
            actual="ok" if not wip_bad else f"tests {wip_bad}[0], the byte clocked during the command",
            check_type="constraint",
        )
    )

    # Check 11: the "Flash verify" verdict compares the read-back byte with 0xAB
    wrong = _verify_compare_constants(generated_code)
    details.append(
        CheckDetail(
            check_name="verify_compares_with_0xab",
            passed=not wrong,
            expected="Read-back byte compared with 0xAB for the verify verdict",
            actual="ok" if not wrong else f"compared with {', '.join(hex(v) for v in wrong)}",
            check_type="constraint",
        )
    )

    return details


def _wip_mask_re(text: str, names: dict[str, int]) -> str:
    one = {n for n, v in names.items() if v == 1}
    for m in re.finditer(r"#define\s+(\w+)[ \t]+\(?\s*(?:BIT\s*\(\s*0\s*\)|1[uU]?\s*<<\s*0)\s*\)?", text):
        one.add(m.group(1))
    return r"(?:BIT\s*\(\s*0\s*\)|\(?\s*1[uU]?\s*<<\s*0\s*\)?|0[xX]0*1[uU]?\b|\b1[uU]?\b" + "".join(
        rf"|\b{re.escape(n)}\b" for n in one
    ) + ")"


def _rx_slot_len(text: str, names: dict[str, int], arr: str) -> int | None:
    """Length of the spi_buf that starts at ``arr`` when it is the first
    buffer of its set (so ``arr[0]`` is clocked in during the command byte);
    None when it is not first, or the length cannot be folded."""
    best = None
    for m in re.finditer(rf"\.buf\s*=\s*(?:\(\s*\w+\s*\*\s*\)\s*)?&?\s*{re.escape(arr)}\b(?:\s*\[\s*0\s*\])?\s*[,}}]", text):
        open_b = text.rfind("{", 0, m.start())
        close_b = text.find("}", m.start())
        if open_b == -1 or close_b == -1:
            continue
        before = text[:open_b].rstrip()
        if before.endswith(","):
            continue  # a later element of an spi_buf array
        lm = re.search(r"\.len\s*=\s*([^,}]+)", text[open_b:close_b + 1])
        if not lm:
            continue
        expr = lm.group(1).strip()
        sz = re.fullmatch(r"sizeof\s*\(?\s*(\w+)\s*\)?", expr)
        if sz:
            decl = re.search(rf"\b(?:u?int8_t|unsigned\s+char|char)\s+{re.escape(sz.group(1))}\s*\[\s*(\w+)\s*\]", text)
            val = None
            if decl:
                val = _int_literal(decl.group(1))
                val = names.get(decl.group(1)) if val is None else val
        else:
            val = _int_literal(expr)
            val = names.get(expr) if val is None else val
        if val is not None:
            best = max(best or 0, val)
    return best


def _wip_reads_command_slot(code: str) -> str | None:
    """Name of the RX array whose element 0 (the command-phase byte) is
    tested for WIP, when that array is a multi-byte buffer that starts the
    receive set; else None."""
    text = _noise_blanked(code)
    names = _named_ints(text)
    mask = _wip_mask_re(text, names)
    arrays: set[str] = set()
    elem0 = r"(\w+)\s*\[\s*0\s*\]"
    for m in re.finditer(rf"{elem0}\s*\)?\s*&\s*{mask}|{mask}\s*&\s*\(?\s*{elem0}", text):
        arrays.add(m.group(1) or m.group(2))
    for m in re.finditer(rf"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?{elem0}\s*;", text):
        var = m.group(1)
        if re.search(rf"\b{re.escape(var)}\s*\)?\s*&\s*{mask}|{mask}\s*&\s*\(?\s*{re.escape(var)}\b", text):
            arrays.add(m.group(2))
    for arr in sorted(arrays):
        n = _rx_slot_len(text, names, arr)
        if n is not None and n >= 2:
            return arr
    return None


def _verify_compare_constants(code: str) -> list[int]:
    """Constants (other than 0) the verify verdict compares against, when
    0xAB is not among them; empty when the verdict is fine or unknown."""
    text = _noise_blanked(code)
    names = _named_ints(text)
    conds = []
    for lit in re.finditer(r'"[^"\n]*verif[^"\n]*"', code, re.IGNORECASE):
        pos = lit.start()
        best = None
        for m in re.finditer(r"\bif\s*\(", text[:pos]):
            open_idx = m.end() - 1
            close = _match_close(text, open_idx, "(", ")")
            end = _statement_end(text, close + 1)
            e = re.match(r"\s*else\b", text[end:])
            full = _statement_end(text, end + e.end()) if e else end
            if close < pos < full:
                best = text[open_idx + 1 : close]
        if best is None:
            t = re.search(r"([^;{}()]*(?:\([^;{}]*\))?[^;{}?]*)\?\s*$", text[:pos])
            if t:
                best = t.group(1)
        if best is not None:
            conds.append(best)
    found: set[int] = set()
    for cond in conds:
        cond = re.sub(r"\[[^\]]*\]", "[]", cond)
        for atom in re.split(r"&&|\|\|", cond):
            m = re.fullmatch(r"\s*\(*\s*(.+?)\s*(==|!=)\s*(.+?)\s*\)*\s*", atom)
            if not m:
                continue
            for side in (m.group(1), m.group(3)):
                side = re.sub(r"^\(\s*(?:u?int\d+_t|unsigned\s+char|char|int)\s*\)", "", side.strip().strip("()")).strip()
                v = _int_literal(side)
                v = names.get(side) if v is None else v
                if v is not None:
                    found.add(v)
    if 0xAB in found:
        return []
    return sorted(v for v in found if v != 0)
