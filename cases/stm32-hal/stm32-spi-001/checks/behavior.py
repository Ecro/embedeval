"""Behavioral checks for STM32 HAL SPI master communication application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains


_SPI_XFER = [
    "HAL_SPI_Transmit",
    "HAL_SPI_Receive",
    "HAL_SPI_TransmitReceive",
    "HAL_SPI_Transmit_IT",
    "HAL_SPI_Receive_IT",
    "HAL_SPI_TransmitReceive_IT",
    "HAL_SPI_Transmit_DMA",
    "HAL_SPI_Receive_DMA",
    "HAL_SPI_TransmitReceive_DMA",
]
_CS_HIGH = "embedeval_cs_high_"
_SPI_CLK = "embedeval_spi1_clk_on_"


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _mark_writepin(code: str, states: tuple[str, ...], marker: str) -> str:
    """Rename HAL_GPIO_WritePin calls whose third argument is one of ``states``.

    The argument list is matched by balanced parentheses, so a function-like
    macro without a trailing ``;`` is not read together with the next line.
    """
    out, last = [], 0
    for m in re.finditer(r"\bHAL_GPIO_WritePin\s*\(", code):
        if m.start() < last:
            continue
        depth, i, args, start = 0, m.end() - 1, [], m.end()
        while i < len(code):
            ch = code[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append(code[start:i])
                    break
            elif ch == "," and depth == 1:
                args.append(code[start:i])
                start = i + 1
            i += 1
        if len(args) == 3 and args[2].strip().strip("()").strip() in states:
            out.append(code[last : m.start()] + marker + "(")
            last = m.end()
    out.append(code[last:])
    return "".join(out)


def _mark_cs_high(code: str) -> tuple[str, list[str]]:
    """Rename every GPIO set-high write to a marker call; return CS-high names.

    Function-like macros whose body is such a write are returned as well, so
    `CS_HIGH();` counts at its call site.
    """
    code = _mark_writepin(code, ("GPIO_PIN_SET", "1", "1U", "1u"), _CS_HIGH)
    code = re.sub(
        r"->\s*BSRR\s*=\s*(?![^;]*<<\s*16)", "-> BSRR = " + _CS_HIGH + "() + ", code
    )
    names = [_CS_HIGH]
    for macro in re.finditer(r"^\s*#\s*define\s+(\w+)\s*\([^)]*\)(.*)$", code, re.MULTILINE):
        if _CS_HIGH in macro.group(2):
            names.append(macro.group(1))
    return code, names


def _reachers(bodies: dict[str, str], targets: set[str], depth: int = 3) -> set[str]:
    """Names (targets plus functions) whose call reaches a target."""
    reach = set(targets)
    for _ in range(depth):
        for name, body in bodies.items():
            if name not in reach and any(
                re.search(rf"\b{re.escape(t)}\s*\(", body) for t in reach
            ):
                reach.add(name)
    return reach


def _cs_high_after_last_transfer(code: str) -> bool:
    marked, cs_names = _mark_cs_high(_blank_noise(code))
    bodies = dict(function_bodies(marked))
    spi_reach = _reachers(bodies, set(_SPI_XFER))
    cs_reach = _reachers(bodies, set(cs_names))
    call = re.compile(r"\b(\w+)\s*\(")
    for name, body in bodies.items():
        calls = [(m.start(), m.group(1)) for m in call.finditer(body) if m.group(1) != name]
        spi_calls = [pos for pos, callee in calls if callee in spi_reach]
        if not spi_calls:
            continue
        last = spi_calls[-1]
        if any(pos > last and callee in cs_reach for pos, callee in calls):
            return True
    return False


def _spi_clock_before_init(code: str) -> bool:
    marked = re.sub(r"\b__HAL_RCC_SPI1_CLK_ENABLE\s*\(", _SPI_CLK + "(", _blank_noise(code))
    marked = re.sub(
        r"\bRCC\s*->\s*APB2ENR\s*\|=\s*(?=[^;]*\bRCC_APB2ENR_SPI1EN\b)",
        "RCC->APB2ENR |= " + _SPI_CLK + "() | ",
        marked,
    )
    msp = dict(function_bodies(marked)).get("HAL_SPI_MspInit", "")
    if re.search(rf"\b{_SPI_CLK}\s*\(", msp):
        return True
    return ordered_in_call_flow(marked, [_SPI_CLK], ["HAL_SPI_Init"])


_CS_LOW = "embedeval_cs_low_"
_INF_LOOP = re.compile(r"\bwhile\s*\(\s*(?:1|true|TRUE|1U|1u)\s*\)|\bfor\s*\(\s*;\s*;\s*\)")


def _mark_cs_low(code: str) -> tuple[str, list[str]]:
    """Rename every GPIO reset write to a marker call; return CS-low names."""
    code = _mark_writepin(code, ("GPIO_PIN_RESET", "0", "0U", "0u"), _CS_LOW)
    code = re.sub(r"->\s*BSRR\s*=\s*(?=[^;]*<<\s*16)", "-> BSRR = " + _CS_LOW + "() + ", code)
    code = re.sub(r"->\s*BRR\s*=\s*", "-> BRR = " + _CS_LOW + "() + ", code)
    code = re.sub(r"->\s*ODR\s*&=\s*", "-> ODR &= " + _CS_LOW + "() + ", code)
    names = [_CS_LOW]
    for macro in re.finditer(r"^\s*#\s*define\s+(\w+)\s*\([^)]*\)(.*)$", code, re.MULTILINE):
        if _CS_LOW in macro.group(2):
            names.append(macro.group(1))
    return code, names


def _cs_marked(code: str) -> tuple[str, list[str], list[str]]:
    marked, high = _mark_cs_high(_blank_noise(code))
    marked, low = _mark_cs_low(marked)
    return marked, high, low


def _innermost_block(body: str, pos: int) -> tuple[int, int]:
    """(open, close) offsets of the innermost ``{...}`` around ``pos`` in body."""
    depth, i = 0, pos
    while i > 0:
        i -= 1
        if body[i] == "}":
            depth += 1
        elif body[i] == "{":
            if depth == 0:
                return i, _brace_close(body, i)
            depth -= 1
    return 0, len(body)


def _brace_close(body: str, open_brace: int) -> int:
    depth = 0
    for i in range(open_brace, len(body)):
        if body[i] == "{":
            depth += 1
        elif body[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(body)


def _cs_transactions(code: str):
    """Yield (body, positions) for each function that asserts CS itself and
    then reaches an SPI transfer: positions of its transfer, CS-high and
    CS-low reaches, and its exits (return, endless loop, a call that never
    returns without raising CS)."""
    marked, high, low = _cs_marked(code)
    bodies = dict(function_bodies(marked))
    spi_reach = _reachers(bodies, set(_SPI_XFER))
    high_reach = _reachers(bodies, set(high))
    low_reach = _reachers(bodies, set(low))
    stuck = {
        name for name, body in bodies.items()
        if _INF_LOOP.search(body) and name not in high_reach and name != "main"
    }
    call = re.compile(r"\b(\w+)\s*\(")
    for name, body in bodies.items():
        calls = [(m.start(), m.group(1)) for m in call.finditer(body) if m.group(1) != name]
        lows = [p for p, c in calls if c in low_reach and c not in spi_reach]
        xfers = [p for p, c in calls if c in spi_reach and c not in low_reach]
        if not lows or not any(x > lows[0] for x in xfers):
            continue
        xfers = [x for x in xfers if x > lows[0]]
        highs = [p for p, c in calls if c in high_reach and c not in spi_reach]
        exits = [m.start() for m in re.finditer(r"\breturn\b", body)]
        exits += [m.start() for m in _INF_LOOP.finditer(body)]
        exits += [p for p, c in calls if c in stuck]
        yield body, xfers, sorted(highs), [p for p, c in calls if c in low_reach], sorted(exits)


def _cs_released_on_error_exits(code: str) -> bool:
    """Every exit taken between the first transfer and the final CS release
    raises CS first, inside a block that encloses the exit."""
    for body, xfers, highs, _lows, exits in _cs_transactions(code):
        later_highs = [h for h in highs if h > xfers[0]]
        if not later_highs:
            continue  # released elsewhere; cs_deasserted_after_transfer judges that
        for e in exits:
            if not xfers[0] < e < later_highs[-1]:
                continue
            ok = False
            for h in highs:
                if xfers[0] < h < e:
                    b_open, b_close = _innermost_block(body, h)
                    if b_open < e <= b_close:
                        ok = True
            if not ok:
                return False
    return True


def _cs_held_between_write_and_read(code: str) -> bool:
    """No CS release falls through to a later transfer unless CS is asserted
    again first (a release followed by an exit is an error path)."""
    for body, xfers, highs, lows, exits in _cs_transactions(code):
        for h in highs:
            nxt = [x for x in xfers if x > h]
            if not nxt or h < xfers[0]:
                continue
            b_open, b_close = _innermost_block(body, h)
            if any(h < e < min(b_close, nxt[0]) for e in exits):
                continue  # an error path that leaves before the next transfer
            if not any(h < lo < nxt[0] for lo in lows):
                return False
    return True


def _cs_idle_high_before_first_assert(code: str) -> bool:
    marked, high, low = _cs_marked(code)
    return ordered_in_call_flow(marked, high, low)


def _cs_low_before_transfer(code: str) -> bool:
    marked, _high, low = _cs_marked(code)
    return ordered_in_call_flow(marked, low, _SPI_XFER)


# --- call-result helper (shared shape across the STM32 cases) -------------
_DECL_TOKENS_OK = {"return", "else", "do", "case"}


def _rc_sites(body: str, api: str) -> list[int]:
    out = []
    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body):
        prev = re.search(r"(\w+|\S)$", body[: m.start()].rstrip())
        tok = prev.group(1) if prev else ""
        if tok == "*" or (re.fullmatch(r"\w+", tok) and tok not in _DECL_TOKENS_OK):
            continue  # a declaration, not a call
        out.append(m.start())
    return out


def _rc_stmt_prefix(body: str, pos: int) -> str:
    """Text of the statement that contains ``pos``, up to ``pos``."""
    i, depth = pos, 0
    while i > 0:
        ch = body[i - 1]
        if ch == ")":
            depth += 1
        elif ch == "(" and depth:
            depth -= 1
        elif ch in ";{}" and depth == 0:
            break
        i -= 1
    return body[i:pos]


def _rc_var_use(rest: str, var: str, depth: int = 2) -> str | None:
    """How ``var`` is first used decisively in ``rest``.

    A stored status handed to a function is treated like the call itself
    handed to one (``CHECK(api(...))``): passed bare it counts as tested;
    when that function's result is stored (``status = map(st);``) the new
    variable must in turn be tested.
    """
    for m in re.finditer(rf"(?<![\w.>]){re.escape(var)}\b(?!\s*\()", rest):
        if re.match(r"\s*=(?!=)", rest[m.end():]):
            return None  # overwritten before anything looked at it
        pre = _rc_stmt_prefix(rest, m.start())
        if re.search(r"\b(?:if|while|switch)\s*\(", pre) or re.match(r"\s*\?", rest[m.end():]):
            return "checked"
        if re.search(r"\breturn\b", pre):
            return "returned"
        arg_of = re.search(r"\b(\w+)\s*\([^()]*$", pre)
        if arg_of and arg_of.group(1) not in ("sizeof", "for") and not re.search(
            r"\(\s*void\s*\)\s*\w+\s*\([^()]*$", pre
        ):
            assign = re.search(
                r"([A-Za-z_]\w*(?:(?:\.|->)\w+|\[[^\]]*\])*)\s*(?:\|=|=)\s*"
                r"(?:\([\w\s\*]+\)\s*)?\w+\s*\([^()]*$",
                pre,
            )
            if not assign:
                return "checked"
            if depth <= 0:
                return None
            end = rest.find(";", m.end())
            return _rc_var_use(rest[end + 1 :] if end != -1 else "", assign.group(1), depth - 1)
    return None


def _call_result_checked(code: str, api: str, depth: int = 2) -> bool | None:
    """True when every call of ``api`` has its result tested; None if never called.

    Accepted: the call in an if/while/switch condition (``if ((s = api(...))
    != HAL_OK)`` too), its result stored with ``=``/``|=`` in a variable a
    later condition or ``?:`` reads before overwriting it, the call passed
    straight into another function or macro (``CHECK(api(...))``), and
    ``return api(...)`` / ``return var`` from a helper whose own result is
    checked (followed ``depth`` helpers up).
    """
    blanked = blank_comments(code)
    blanked = re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), blanked
    )
    found = False
    for fname, body in function_bodies(blanked):
        for pos in _rc_sites(body, api):
            found = True
            pre = _rc_stmt_prefix(body, pos)
            end = body.find(";", pos)
            rest = body[end + 1:] if end != -1 else ""
            verdict = None
            assign = re.search(
                r"([A-Za-z_]\w*(?:(?:\.|->)\w+|\[[^\]]*\])*)\s*(\|=|=)\s*(?:\([\w\s\*]+\)\s*)?$",
                pre,
            )
            if re.search(r"\b(?:if|while|switch)\s*\(", pre):
                verdict = "checked"
            elif re.search(r"\breturn\b", pre):
                verdict = "returned"
            elif assign:
                verdict = _rc_var_use(rest, assign.group(1))
            elif re.search(r"\b\w+\s*\([^()]*$", pre) and not re.search(r"\(\s*void\s*\)\s*$", pre):
                verdict = "checked"
            if verdict == "returned":
                verdict = (
                    "checked"
                    if fname != "main" and depth > 0 and _call_result_checked(code, fname, depth - 1)
                    else None
                )
            if verdict != "checked":
                return False
    return True if found else None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate STM32 HAL SPI behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: CS asserted (low) before transfer, in call order: some
    # function reaches a CS-low write (directly, via a helper or a macro)
    # before it reaches an SPI transfer. A whole-file offset passed code that
    # never asserted CS, because the assert helper's body sits above main().
    cs_before_tx = _cs_low_before_transfer(generated_code)
    details.append(
        CheckDetail(
            check_name="cs_asserted_before_transfer",
            passed=cs_before_tx,
            expected="CS pin driven low (GPIO_PIN_RESET) before SPI transfer",
            actual="correct order" if cs_before_tx else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: CS deasserted (high) after transfer
    # Some function that performs (or calls a helper that performs) the SPI
    # transfer must, after its last transfer, reach a CS-high write -- either
    # directly or through a helper such as cs_deassert(). Whole-file rfind()
    # failed every answer that defined the deassert helper above main(), and
    # passed the reference only because MX_GPIO_Init (defined last) sets CS
    # high at start-up.
    cs_after_tx = _cs_high_after_last_transfer(generated_code)
    details.append(
        CheckDetail(
            check_name="cs_deasserted_after_transfer",
            passed=cs_after_tx,
            expected="CS pin driven high (GPIO_PIN_SET) after SPI transfer",
            actual="correct order" if cs_after_tx else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: HAL return value checked (error handling)
    has_hal_ok_check = any(
        p in generated_code
        for p in ["HAL_OK", "!= HAL_OK", "== HAL_OK", "HAL_ERROR"]
    )
    details.append(
        CheckDetail(
            check_name="hal_return_checked",
            passed=has_hal_ok_check,
            expected="HAL_SPI return value checked (HAL_OK)",
            actual="present" if has_hal_ok_check else "missing",
            check_type="constraint",
        )
    )

    # Check 3b: every SPI transfer's status is tested (prompt: handle SPI
    # errors). Any test counts: if/while/switch, a stored status read later,
    # or a helper that returns it to a caller that tests it.
    xfer_checks = [
        _call_result_checked(generated_code, api) for api in _SPI_XFER
    ]
    xfers_checked = any(v is True for v in xfer_checks) and not any(
        v is False for v in xfer_checks
    )
    details.append(
        CheckDetail(
            check_name="spi_transfer_status_checked",
            passed=xfers_checked,
            expected="the HAL status of every SPI transmit/receive is tested",
            actual="all tested" if xfers_checked else "a transfer's status is never tested",
            check_type="constraint",
        )
    )

    # Check 3c: an error path that leaves the transaction (return, endless
    # loop, a handler that never returns) raises CS before it does.
    cs_released = _cs_released_on_error_exits(generated_code)
    details.append(
        CheckDetail(
            check_name="cs_released_on_error_path",
            passed=cs_released,
            expected="CS driven high before leaving a failed transfer",
            actual="released" if cs_released else "an error exit leaves CS asserted",
            check_type="constraint",
        )
    )

    # Check 3d: CS stays asserted from the command write through the
    # response read (releasing it in between ends the transaction).
    cs_held = _cs_held_between_write_and_read(generated_code)
    details.append(
        CheckDetail(
            check_name="cs_held_between_write_and_read",
            passed=cs_held,
            expected="CS stays low between the command write and the response read",
            actual="held" if cs_held else "CS released between write and read",
            check_type="constraint",
        )
    )

    # Check 3e: CS is driven high (idle) before it is first asserted, so it
    # does not sit asserted from GPIO init until the first transaction.
    cs_idle = _cs_idle_high_before_first_assert(generated_code)
    details.append(
        CheckDetail(
            check_name="cs_idle_high_before_first_assert",
            passed=cs_idle,
            expected="CS driven high at init, before the first assert",
            actual="idle high" if cs_idle else "CS never driven high before first assert",
            check_type="constraint",
        )
    )

    # Check 4: Master mode configured
    has_master_mode = scoped_contains(generated_code, 'SPI_MODE_MASTER', scope='code_only')
    details.append(
        CheckDetail(
            check_name="spi_master_mode_set",
            passed=has_master_mode,
            expected="SPI_MODE_MASTER configured",
            actual="present" if has_master_mode else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Clock enable before HAL_SPI_Init
    # Either the SPI1 clock is enabled before HAL_SPI_Init() in call order,
    # or it is enabled in HAL_SPI_MspInit(), which HAL_SPI_Init() calls (the
    # CubeMX layout). Only the CLK_ENABLE macro (or the RCC enable bit) counts:
    # the old `__HAL_RCC_SPI` prefix also matched __HAL_RCC_SPI1_FORCE_RESET.
    clock_before_init = _spi_clock_before_init(generated_code)
    details.append(
        CheckDetail(
            check_name="spi_clock_before_init",
            passed=clock_before_init,
            expected="SPI clock enabled before HAL_SPI_Init",
            actual="correct order" if clock_before_init else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "STM32_HAL"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/POSIX APIs (STM32 HAL is expected)",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
