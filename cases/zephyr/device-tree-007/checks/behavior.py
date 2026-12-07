"""Behavioral checks for the USART kernel clock Device Tree overlay.

On STM32 Zephyr selects a peripheral's kernel ("domain") clock with a second
``clocks`` entry, ``<&rcc STM32_SRC_xxx yyy_SEL(n)>``; the first entry stays
the bus clock gate. Binding validity is judged at L1 against nucleo_g474re
(Linux's ``assigned-clocks`` is not part of the STM32 bindings).
"""

import re

from embedeval.check_utils import (
    dt_int,
    dt_node_bodies,
    dt_node_status_okay,
    dt_property_cells,
    dt_strip_children,
    strip_comments,
)
from embedeval.models import CheckDetail

_USART1_APB2_BIT = 14  # RCC_APB2ENR.USART1EN


def _is_bus_clock(group: list[str]) -> bool:
    """``<&rcc STM32_CLOCK(APB2, 14U)>`` or ``<&rcc STM32_CLOCK_BUS_APB2 0x4000>``."""
    if not group or group[0] != "&rcc":
        return False
    rest = " ".join(group[1:])
    m = re.fullmatch(r"STM32_CLOCK\(\s*APB2\s*,\s*(\w+)\s*\)", rest)
    if m:
        return dt_int(m.group(1)) == _USART1_APB2_BIT
    m = re.fullmatch(r"STM32_CLOCK_BUS_APB2\s+(\S+)", rest)
    if m:
        bit = re.fullmatch(r"BIT\(\s*(\d+)\s*\)", m.group(1))
        value = 1 << int(bit.group(1)) if bit else dt_int(m.group(1))
        return value == 1 << _USART1_APB2_BIT
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate the bus clock, the HSI kernel clock and the HSI enable."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)
    usart = " ".join(dt_strip_children(b) for b in dt_node_bodies(code, "&usart1"))
    clocks = dt_property_cells(usart, "clocks") or []

    def add(name: str, passed: bool, expected: str, actual: str) -> None:
        details.append(
            CheckDetail(
                check_name=name,
                passed=passed,
                expected=expected,
                actual=actual,
                check_type="constraint",
            )
        )

    add(
        "bus_clock_kept",
        bool(clocks) and _is_bus_clock(clocks[0]),
        "first clocks entry: <&rcc STM32_CLOCK(APB2, 14U)>",
        str(clocks[0]) if clocks else "no clocks property",
    )

    domain = clocks[1] if len(clocks) > 1 else []
    sel = re.fullmatch(r"USART1_SEL\(\s*(\w+)\s*\)", " ".join(domain[2:]))
    hsi = (
        len(domain) >= 3
        and domain[0] == "&rcc"
        and domain[1] == "STM32_SRC_HSI"
        and bool(sel)
        and dt_int(sel.group(1)) == 2
    )
    add(
        "kernel_clock_hsi16",
        hsi,
        "second clocks entry: <&rcc STM32_SRC_HSI USART1_SEL(2)>",
        str(domain) if domain else "no kernel clock entry",
    )

    add(
        "hsi_oscillator_enabled",
        dt_node_status_okay(code, "&clk_hsi"),
        '&clk_hsi { status = "okay"; } (HSI is disabled on this board)',
        "",
    )

    add(
        "usart1_status_okay",
        dt_node_status_okay(code, "&usart1"),
        '&usart1 { status = "okay"; }',
        "",
    )
    return details
