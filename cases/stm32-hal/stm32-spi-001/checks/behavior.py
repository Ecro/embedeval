"""Behavioral checks for STM32 HAL SPI master communication application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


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


def _mark_cs_high(code: str) -> tuple[str, list[str]]:
    """Rename every GPIO set-high write to a marker call; return CS-high names.

    Function-like macros whose body is such a write are returned as well, so
    `CS_HIGH();` counts at its call site.
    """
    code = re.sub(
        r"\bHAL_GPIO_WritePin\s*\((?=[^;]*\bGPIO_PIN_SET\b)", _CS_HIGH + "(", code
    )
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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate STM32 HAL SPI behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: CS asserted (low) before transfer
    # Pattern: GPIO_PIN_RESET before HAL_SPI_Transmit/TransmitReceive
    cs_low_pos = -1
    for token in ["GPIO_PIN_RESET", "GPIO_PIN_Reset"]:
        pos = find_in_code(generated_code, token)
        if pos != -1:
            cs_low_pos = pos if cs_low_pos == -1 else min(cs_low_pos, pos)

    spi_tx_pos = -1
    for token in ["HAL_SPI_Transmit", "HAL_SPI_TransmitReceive"]:
        pos = find_in_code(generated_code, token)
        if pos != -1:
            spi_tx_pos = pos if spi_tx_pos == -1 else min(spi_tx_pos, pos)

    cs_before_tx = cs_low_pos != -1 and spi_tx_pos != -1 and cs_low_pos < spi_tx_pos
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
