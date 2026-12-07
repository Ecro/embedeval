"""Behavioral checks for the uart0 pin control Device Tree overlay.

Binding validity is judged at L1 by merging the overlay into the nrf52840dk
devicetree; that is where a lone ``pinctrl-names = "default"`` fails, because
the board already gives uart0 a ``pinctrl-1`` sleep state. These checks cover
the pins and states the prompt asks for.
"""

import re

from embedeval.check_utils import (
    dt_iter_nodes,
    dt_node_bodies,
    dt_node_status_okay,
    dt_property_cells,
    dt_strip_children,
    dt_string_values,
    strip_comments,
)
from embedeval.models import CheckDetail


def _psel(signal: str, port: int, pin: int) -> re.Pattern[str]:
    return re.compile(rf"NRF_PSEL\(\s*{signal}\s*,\s*{port}\s*,\s*{pin}\s*\)")


TX = _psel("UART_TX", 1, 2)
RX = _psel("UART_RX", 1, 1)


def _state_groups(code: str, phandle: list[list[str]] | None) -> list[str]:
    """Own properties of each group in the pinctrl state ``phandle`` points to."""
    if not phandle or not phandle[0]:
        return []
    label = phandle[0][0].lstrip("&")
    names = [name for lbl, name, _own in dt_iter_nodes(code) if lbl == label]
    groups: list[str] = []
    for name in names:
        for body in dt_node_bodies(code, name):
            groups += [own for _l, _n, own in dt_iter_nodes(body)]
    return groups


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate uart0's pin states."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)
    uart = " ".join(dt_strip_children(b) for b in dt_node_bodies(code, "&uart0"))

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

    linux = re.search(r"\b(?:pinctrl-single|pinmux\s*=|function\s*=)", code)
    add(
        "no_linux_pinctrl_style",
        not linux,
        "nRF pinctrl (psels / NRF_PSEL), not Linux pinmux properties",
        "clean" if not linux else linux.group(0),
    )

    names = dt_string_values(uart, "pinctrl-names")
    add(
        "pinctrl_names_default_sleep",
        names == ["default", "sleep"],
        'pinctrl-names = "default", "sleep"',
        str(names),
    )

    default = _state_groups(code, dt_property_cells(uart, "pinctrl-0"))
    sleep = _state_groups(code, dt_property_cells(uart, "pinctrl-1"))
    add(
        "default_state_defined",
        bool(default),
        "pinctrl-0 points at a state defined in &pinctrl",
        f"{len(default)} group(s)",
    )

    add(
        "default_tx_p1_02",
        any(TX.search(g) for g in default),
        "NRF_PSEL(UART_TX, 1, 2) in the default state",
        "",
    )
    rx_group = [g for g in default if RX.search(g)]
    add(
        "default_rx_p1_01_pull_up",
        bool(rx_group) and all("bias-pull-up" in g for g in rx_group),
        "NRF_PSEL(UART_RX, 1, 1) with bias-pull-up in the default state",
        "missing"
        if not rx_group
        else ("no pull-up" if "bias-pull-up" not in rx_group[0] else ""),
    )

    sleep_ok = (
        any(TX.search(g) for g in sleep)
        and any(RX.search(g) for g in sleep)
        and all("low-power-enable" in g for g in sleep)
    )
    add(
        "sleep_state_same_pins_low_power",
        sleep_ok,
        "pinctrl-1 state with TX P1.02 and RX P1.01, low-power-enable",
        f"{len(sleep)} group(s)",
    )

    add(
        "uart0_status_okay",
        dt_node_status_okay(code, "&uart0"),
        '&uart0 { status = "okay"; }',
        "",
    )
    return details
