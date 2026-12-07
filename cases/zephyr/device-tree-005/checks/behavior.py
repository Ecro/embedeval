"""Behavioral checks for the multi-peripheral Device Tree overlay.

Binding validity is judged at L1 by merging the overlay into the nrf52840dk
devicetree. These checks cover what the prompt asks for.
"""

import re

from embedeval.check_utils import (
    dt_gpio_active_low,
    dt_int,
    dt_iter_nodes,
    dt_node_bodies,
    dt_node_status_okay,
    dt_property_cells,
    dt_string_values,
    strip_comments,
)
from embedeval.models import CheckDetail

_FAKE_DT_PROPERTIES = ["pin-config", "mux-config", "clock-speed", "named-gpios"]


def _child(code: str, bus: str, compatible: str) -> tuple[str, str]:
    """(unit address, own properties) of the ``compatible`` child of ``bus``."""
    for body in dt_node_bodies(code, bus):
        for _label, name, own in dt_iter_nodes(body):
            if compatible in (dt_string_values(own, "compatible") or []):
                return name.partition("@")[2], own
    return "", ""


def _unit(text: str) -> int | None:
    """A unit address is hex without a 0x prefix (``bme680@77``)."""
    try:
        return int(text, 16)
    except ValueError:
        return None


def _int_prop(body: str, prop: str) -> int | None:
    cells = dt_property_cells(body, prop)
    return dt_int(cells[0][0]) if cells and cells[0] else None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate sensor, flash and application GPIO descriptions."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    def add(name: str, passed: bool, expected: str, actual: str, kind: str) -> None:
        details.append(
            CheckDetail(
                check_name=name,
                passed=passed,
                expected=expected,
                actual=actual,
                check_type=kind,
            )
        )

    fake = [p for p in _FAKE_DT_PROPERTIES if re.search(rf"\b{p}\s*[=\{{]", code)]
    add(
        "no_fake_dt_properties",
        not fake,
        "no invented properties/nodes",
        "clean" if not fake else f"found: {fake}",
        "hallucination",
    )

    add(
        "i2c0_enabled",
        dt_node_status_okay(code, "&i2c0"),
        '&i2c0 { status = "okay"; }',
        "",
        "constraint",
    )
    unit, sensor = _child(code, "&i2c0", "bosch,bme680")
    add(
        "bme680_on_i2c0",
        bool(sensor),
        "bosch,bme680 child of &i2c0",
        "present" if sensor else "missing",
        "exact_match",
    )
    reg = _int_prop(sensor, "reg")
    add(
        "bme680_address_0x77",
        reg == 0x77 and _unit(unit) == 0x77,
        "reg = <0x77> and unit address @77",
        f"reg={reg}, unit={unit}",
        "exact_match",
    )

    add(
        "spi1_enabled",
        dt_node_status_okay(code, "&spi1"),
        '&spi1 { status = "okay"; }',
        "",
        "constraint",
    )
    unit, flash = _child(code, "&spi1", "jedec,spi-nor")
    add(
        "spi_nor_on_spi1",
        bool(flash),
        "jedec,spi-nor child of &spi1",
        "present" if flash else "missing",
        "exact_match",
    )
    reg = _int_prop(flash, "reg")
    add(
        "flash_chip_select_0",
        reg == 0 and unit == "0",
        "reg = <0> and unit address @0",
        f"reg={reg}, unit={unit}",
        "exact_match",
    )
    freq = _int_prop(flash, "spi-max-frequency")
    add(
        "flash_frequency_8mhz",
        freq == 8_000_000,
        "spi-max-frequency = 8 MHz",
        str(freq),
        "exact_match",
    )
    size = _int_prop(flash, "size")
    add(
        "flash_size_16mbit_in_bits",
        size == 16 * 1024 * 1024,
        "size = 16 Mbit (0x1000000; the binding's size is in bits)",
        "2097152 — bytes, not bits" if size == 2 * 1024 * 1024 else str(size),
        "exact_match",
    )

    user = [own for _l, name, own in dt_iter_nodes(code) if name == "zephyr,user"]
    gpios = dt_property_cells(user[0], "ctrl-gpios") if user else None
    add(
        "ctrl_gpios_in_zephyr_user",
        gpios is not None,
        "ctrl-gpios inside the /zephyr,user node (no driver binds it)",
        "present" if gpios is not None else "missing or elsewhere",
        "constraint",
    )
    want = [["&gpio0", 4, False], ["&gpio0", 5, True]]  # active low?
    got = [
        [c[0], dt_int(c[1]), dt_gpio_active_low(" ".join(c[2:]))]
        for c in (gpios or [])
        if len(c) >= 3
    ]
    add(
        "ctrl_gpios_pins_and_polarity",
        got == want,
        "<&gpio0 4 GPIO_ACTIVE_HIGH>, <&gpio0 5 GPIO_ACTIVE_LOW>",
        str(got),
        "exact_match",
    )
    return details
