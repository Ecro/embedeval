"""Behavioral checks for the SPI NOR flash Device Tree overlay.

Binding validity (declared properties, label clashes such as reusing the
SoC's ``flash0`` label) is judged at L1 by merging the overlay into the
nrf52840dk devicetree. These checks cover what the prompt asks for.
"""

import re

from embedeval.check_utils import (
    dt_int,
    dt_node_bodies,
    dt_node_status_okay,
    dt_property_cells,
    strip_comments,
)
from embedeval.models import CheckDetail

_FLASH_BITS = 8 * 1024 * 1024  # 1 MiB part; jedec,spi-nor "size" is in bits


def _flash_body(code: str) -> str:
    for body in dt_node_bodies(code, "&spi1"):
        m = re.search(r'compatible\s*=\s*"jedec,spi-nor"', body)
        if m:
            return body
    return ""


def _int_prop(body: str, prop: str) -> int | None:
    cells = dt_property_cells(body, prop)
    return dt_int(cells[0][0]) if cells and cells[0] else None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate the flash node's properties."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)
    flash = _flash_body(code)
    spi1 = " ".join(dt_node_bodies(code, "&spi1"))

    spi1_okay = dt_node_status_okay(code, "&spi1")
    details.append(
        CheckDetail(
            check_name="spi1_parent_enabled",
            passed=spi1_okay,
            expected='&spi1 { status = "okay"; }',
            actual="enabled" if spi1_okay else "spi1 bus not enabled",
            check_type="constraint",
        )
    )

    details.append(
        CheckDetail(
            check_name="jedec_spi_nor_compatible",
            passed=bool(flash),
            expected='flash node with compatible = "jedec,spi-nor" under &spi1',
            actual="present" if flash else "missing",
            check_type="exact_match",
        )
    )

    reg = _int_prop(flash, "reg")
    unit = re.search(r"[\w,-]+@(\w+)\s*\{", spi1)
    details.append(
        CheckDetail(
            check_name="reg_chip_select_0",
            passed=reg == 0 and bool(unit) and unit.group(1) == "0",
            expected="reg = <0> with matching unit address @0",
            actual=f"reg={reg}, unit={unit.group(1) if unit else None}",
            check_type="exact_match",
        )
    )

    freq = _int_prop(flash, "spi-max-frequency")
    details.append(
        CheckDetail(
            check_name="spi_max_frequency_1mhz",
            passed=freq == 1_000_000,
            expected="spi-max-frequency = 1 MHz",
            actual=str(freq),
            check_type="exact_match",
        )
    )

    size = _int_prop(flash, "size")
    if size == _FLASH_BITS:
        actual = "8 Mbit"
    elif size == _FLASH_BITS // 8:
        actual = "1048576 — bytes; the jedec,spi-nor binding's size is in bits"
    else:
        actual = str(size)
    details.append(
        CheckDetail(
            check_name="size_in_bits_8mbit",
            passed=size == _FLASH_BITS,
            expected="size = 8 Mbit (0x800000, in bits)",
            actual=actual,
            check_type="exact_match",
        )
    )

    flash_okay = bool(re.search(r'status\s*=\s*"okay"', flash))
    details.append(
        CheckDetail(
            check_name="flash_status_okay",
            passed=flash_okay,
            expected='status = "okay" on the flash node',
            actual="present" if flash_okay else "missing",
            check_type="exact_match",
        )
    )
    return details
