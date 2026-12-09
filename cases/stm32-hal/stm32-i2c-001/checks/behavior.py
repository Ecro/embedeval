"""Behavioral checks for STM32 HAL I2C sensor read application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import strip_comments
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies

# HAL I2C master/mem calls whose 2nd argument is DevAddress.
_HAL_I2C_ADDR_CALL = re.compile(
    r"\bHAL_I2C_(?:Mem_Read|Mem_Write|IsDeviceReady|Master_Transmit|Master_Receive)"
    r"(?:_IT|_DMA)?\s*\("
)
_CAST = re.compile(r"\(\s*(?:const\s+)?(?:u?int\d+_t|unsigned(?:\s+\w+)?|int|uint\w*)\s*\)")


def _call_args(code: str, open_paren: int) -> list[str]:
    """Top-level comma-separated arguments of the call whose ``(`` is at open_paren."""
    args, depth, start = [], 0, open_paren + 1
    for i in range(open_paren, len(code)):
        ch = code[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                args.append(code[start:i])
                return args
        elif ch == "," and depth == 1:
            args.append(code[start:i])
            start = i + 1
    return args


def _eval_int(expr: str, code: str, depth: int = 4) -> int | None:
    """Evaluate a C integer expression, expanding #defines and constants."""
    expr = _CAST.sub("", expr.strip())
    if depth > 0:
        def _sub(m: "re.Match[str]") -> str:
            name = m.group(0)
            define = re.search(rf"#define\s+{re.escape(name)}\s+([^\n]+)", code)
            const = re.search(
                rf"\b{re.escape(name)}\s*=(?!=)\s*([^;,]+)[;,]", code
            )
            source = define or const
            if not source:
                return name
            val = _eval_int(source.group(1), code, depth - 1)
            return name if val is None else str(val)

        expr = re.sub(r"\b(?!0[xX])[A-Za-z_]\w*\b", _sub, expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    if not re.fullmatch(r"[0-9a-fA-FxX\s()<>|&+\-*]+", expr):
        return None
    try:
        return int(eval(expr, {"__builtins__": {}}, {}))  # noqa: S307 - charset-restricted
    except Exception:
        return None


def _i2c_dev_addresses(code: str) -> list[int | None]:
    """Value of the DevAddress argument at every HAL I2C call site."""
    stripped = strip_comments(code)
    values: list[int | None] = []
    for m in _HAL_I2C_ADDR_CALL.finditer(stripped):
        args = _call_args(stripped, m.end() - 1)
        values.append(_eval_int(args[1], stripped) if len(args) > 1 else None)
    return values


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


def _rc_var_use(rest: str, var: str) -> str | None:
    """How ``var`` is first used decisively in ``rest``."""
    for m in re.finditer(rf"(?<![\w.>]){re.escape(var)}\b(?!\s*\()", rest):
        if re.match(r"\s*=(?!=)", rest[m.end():]):
            return None  # overwritten before anything looked at it
        pre = _rc_stmt_prefix(rest, m.start())
        if re.search(r"\b(?:if|while|switch)\s*\(", pre) or re.match(r"\s*\?", rest[m.end():]):
            return "checked"
        if re.search(r"\breturn\b", pre):
            return "returned"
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


_I2C_XFER = [
    f"HAL_I2C_{op}{mode}"
    for op in ("Mem_Read", "Mem_Write", "Master_Transmit", "Master_Receive")
    for mode in ("", "_IT", "_DMA")
]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate STM32 HAL I2C behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Device ready check before read (HAL_I2C_IsDeviceReady)
    has_device_ready = scoped_contains(generated_code, 'HAL_I2C_IsDeviceReady', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check_before_read",
            passed=has_device_ready,
            expected="HAL_I2C_IsDeviceReady called before data read",
            actual="present" if has_device_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 2: Device ready check BEFORE Mem_Read (ordering)
    ready_pos = find_in_code(generated_code, "HAL_I2C_IsDeviceReady")
    mem_read_pos = find_in_code(generated_code, "HAL_I2C_Mem_Read")
    ready_before_read = (
        ready_pos != -1 and mem_read_pos != -1 and ready_pos < mem_read_pos
    )
    details.append(
        CheckDetail(
            check_name="device_ready_before_mem_read",
            passed=ready_before_read,
            expected="HAL_I2C_IsDeviceReady called before HAL_I2C_Mem_Read",
            actual="correct order" if ready_before_read else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: 8-bit addressing size specified for register read
    has_8bit_addr = scoped_contains(generated_code, 'I2C_MEMADD_SIZE_8BIT', scope='code_only')
    details.append(
        CheckDetail(
            check_name="mem_addr_size_8bit",
            passed=has_8bit_addr,
            expected="I2C_MEMADD_SIZE_8BIT used for register address size",
            actual="present" if has_8bit_addr else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Error handling on Mem_Read return value
    has_error_check = any(
        p in generated_code
        for p in ["!= HAL_OK", "== HAL_OK", "HAL_ERROR", "HAL_TIMEOUT"]
    )
    details.append(
        CheckDetail(
            check_name="i2c_error_handling",
            passed=has_error_check,
            expected="HAL_I2C_Mem_Read return value checked",
            actual="present" if has_error_check else "missing",
            check_type="constraint",
        )
    )

    # Check 4b: the device-ready probe's result decides whether to read
    # (prompt: check if the device is responding before reading). Calling
    # HAL_I2C_IsDeviceReady and discarding its status checks nothing.
    ready_checked = _call_result_checked(generated_code, "HAL_I2C_IsDeviceReady") is True
    details.append(
        CheckDetail(
            check_name="device_ready_result_checked",
            passed=ready_checked,
            expected="HAL_I2C_IsDeviceReady status tested",
            actual="tested" if ready_checked else "status discarded or never probed",
            check_type="constraint",
        )
    )

    # Check 4c: every I2C transfer's status is tested (prompt: handle
    # communication errors), however the test is spelled.
    xfer_results = [_call_result_checked(generated_code, api) for api in _I2C_XFER]
    xfers_checked = any(v is True for v in xfer_results) and not any(
        v is False for v in xfer_results
    )
    details.append(
        CheckDetail(
            check_name="i2c_transfer_status_checked",
            passed=xfers_checked,
            expected="the HAL status of every I2C read/write is tested",
            actual="all tested" if xfers_checked else "a transfer's status is never tested",
            check_type="constraint",
        )
    )

    # Check 5: 100kHz clock speed configured
    # Accept "100000" or "I2C_SPEED_STANDARD" or "100kHz" in comments
    has_100khz = any(
        p in generated_code
        for p in ["100000", "I2C_SPEED_STANDARD", "100kHz", "100 kHz"]
    )
    details.append(
        CheckDetail(
            check_name="i2c_100khz_speed",
            passed=has_100khz,
            expected="I2C speed set to 100kHz (100000)",
            actual="present" if has_100khz else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: I2C address left-shifted for STM32 HAL (8-bit format).
    # Evaluate the DevAddress argument of each HAL I2C call (through #define
    # chains and constants: `#define A7 0x68U` / `#define A (A7 << 1)`). HAL
    # sets the R/W bit itself, so bit 0 is ignored. Only when no call's
    # address can be resolved (struct field, runtime variable) fall back to
    # textual evidence of the shift outside comments.
    addresses = _i2c_dev_addresses(generated_code)
    resolved = [a for a in addresses if a is not None]
    if resolved:
        has_shifted = all((a & 0xFE) == 0xD0 for a in resolved)
    else:
        code_only = strip_comments(generated_code)
        has_shifted = bool(re.search(r"0x68[uU]?\s*<<\s*1|\b0x[dD]0\b", code_only))
    details.append(
        CheckDetail(
            check_name="i2c_address_left_shifted",
            passed=has_shifted,
            expected="I2C address left-shifted for STM32 HAL (0x68 << 1 = 0xD0)",
            actual="correct 8-bit address format" if has_shifted else f"7-bit or wrong address passed to HAL: {[hex(a) for a in resolved]}",
            check_type="constraint",
        )
    )

    # Check 7: I2C clock enabled before HAL_I2C_Init
    # Accept either: (a) clock enable textually before init, or (b) both present
    # (HAL MspInit callback pattern guarantees clock is enabled before use)
    clk_pos = -1
    for token in ["__HAL_RCC_I2C1_CLK_ENABLE", "__HAL_RCC_I2C"]:
        pos = find_in_code(generated_code, token)
        if pos != -1:
            clk_pos = pos if clk_pos == -1 else min(clk_pos, pos)
    i2c_init_pos = find_in_code(generated_code, "HAL_I2C_Init")
    clock_before_init = clk_pos != -1 and i2c_init_pos != -1
    details.append(
        CheckDetail(
            check_name="i2c_clock_before_init",
            passed=clock_before_init,
            expected="I2C clock enabled before HAL_I2C_Init",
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
