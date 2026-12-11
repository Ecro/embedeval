"""Behavioral checks for the CAN controller + transceiver Device Tree overlay.

Binding validity is judged at L1 by merging the overlay into the
nucleo_g474re devicetree (a transceiver child of the controller must be named
``can-transceiver`` and carry ``max-bitrate``; ``phys`` must resolve). These
checks cover what the prompt asks for.
"""

import re

from embedeval.check_utils import (
    dt_gpio_active_low,
    dt_int,
    dt_iter_nodes,
    dt_node_bodies,
    dt_property_cells,
    dt_strip_children,
    dt_string_values,
    strip_comments,
)
from embedeval.models import CheckDetail

_FAKE_DT_PROPERTIES = ["pin-config", "mux-config", "clock-speed", "can-speed"]


def _transceiver(code: str) -> tuple[str | None, str]:
    """(label, own properties) of the node whose compatible lists the MCP2562FD."""
    for label, _name, own in dt_iter_nodes(code):
        if "microchip,mcp2562fd" in (dt_string_values(own, "compatible") or []):
            return label, own
    return None, ""


def _int_prop(body: str, prop: str) -> int | None:
    cells = dt_property_cells(body, prop)
    return dt_int(cells[0][0]) if cells and cells[0] else None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate bitrate, sample point, transceiver wiring and its link."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)
    ctrl = " ".join(dt_strip_children(b) for b in dt_node_bodies(code, "&fdcan1"))
    label, xcvr = _transceiver(code)

    found_fake = [p for p in _FAKE_DT_PROPERTIES if re.search(rf"\b{p}\s*=", code)]
    details.append(
        CheckDetail(
            check_name="no_fake_dt_properties",
            passed=not found_fake,
            expected="No hallucinated CAN properties",
            actual="clean" if not found_fake else f"found: {found_fake}",
            check_type="hallucination",
        )
    )

    # bus-speed is the deprecated spelling of bitrate; Zephyr still honours it.
    bitrate = _int_prop(ctrl, "bitrate")
    if bitrate is None:
        bitrate = _int_prop(ctrl, "bus-speed")
    details.append(
        CheckDetail(
            check_name="bitrate_125k",
            passed=bitrate == 125_000,
            expected="bitrate = <125000> on &fdcan1",
            actual=str(bitrate),
            check_type="exact_match",
        )
    )

    sample_point = _int_prop(ctrl, "sample-point")
    details.append(
        CheckDetail(
            check_name="sample_point_875_permille",
            passed=sample_point == 875,
            expected="sample-point = <875> (per mille)",
            actual=str(sample_point),
            check_type="exact_match",
        )
    )

    compat = dt_string_values(xcvr, "compatible") or []
    gpio_driven = "can-transceiver-gpio" in compat
    details.append(
        CheckDetail(
            check_name="transceiver_has_gpio_driver",
            passed=gpio_driven,
            expected='compatible also lists "can-transceiver-gpio" (the driver)',
            actual=str(compat) if compat else "no transceiver node",
            check_type="constraint",
        )
    )

    # can-transceiver-gpio accepts the pin as standby-gpios (active high:
    # high = standby) or, equivalently, as enable-gpios (active low: the
    # driver drives it low to enable). Either form, with one pin only.
    standby = dt_property_cells(xcvr, "standby-gpios") or []
    enable = dt_property_cells(xcvr, "enable-gpios") or []

    def _pb4(cells: list[list[str]], want_active_low: bool) -> bool:
        return (
            len(cells) == 1
            and len(cells[0]) >= 3
            and cells[0][0] == "&gpiob"
            and dt_int(cells[0][1]) == 4
            and dt_gpio_active_low(" ".join(cells[0][2:])) is want_active_low
        )

    ok_standby = (_pb4(standby, False) and not enable) or (
        _pb4(enable, True) and not standby
    )
    details.append(
        CheckDetail(
            check_name="standby_gpio_pb4_active_high",
            passed=ok_standby,
            expected=(
                "standby-gpios = <&gpiob 4 GPIO_ACTIVE_HIGH> (high = standby), "
                "or enable-gpios = <&gpiob 4 GPIO_ACTIVE_LOW>"
            ),
            actual=f"standby={standby} enable={enable}" if standby or enable else "missing",
            check_type="exact_match",
        )
    )

    max_bitrate = _int_prop(xcvr, "max-bitrate")
    details.append(
        CheckDetail(
            check_name="transceiver_max_bitrate_8m",
            passed=max_bitrate == 8_000_000,
            expected="max-bitrate = <8000000>",
            actual=str(max_bitrate),
            check_type="exact_match",
        )
    )

    phys = dt_property_cells(ctrl, "phys") or []
    linked = bool(label) and phys == [[f"&{label}"]]
    details.append(
        CheckDetail(
            check_name="controller_phys_links_transceiver",
            passed=linked,
            expected="&fdcan1 { phys = <&<transceiver label>>; }",
            actual=f"phys={phys}, transceiver label={label}",
            check_type="constraint",
        )
    )
    return details
