"""Behavioral checks for the USART DMA Device Tree overlay.

On STM32G4 the DMA channels are requested through DMAMUX1:
``<&dmamux1 channel request config>``. USART1's request lines are 24 (RX) and
25 (TX) (RM0440, DMAMUX request table). Binding validity (three cells, labels
that exist) is judged at L1 against nucleo_g474re.
"""

import re

from embedeval.check_utils import (
    dt_int,
    dt_node_bodies,
    dt_node_status_okay,
    dt_property_cells,
    dt_strip_children,
    dt_string_values,
    strip_comments,
)
from embedeval.models import CheckDetail

_WANT = {
    "tx": (0, 25, r"PERIPH_TX|MEMORY_TO_PERIPH"),
    "rx": (1, 24, r"PERIPH_RX|PERIPH_TO_MEMORY"),
}


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate dmas/dma-names and the controllers they need."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)
    usart = " ".join(dt_strip_children(b) for b in dt_node_bodies(code, "&usart1"))
    dmas = dt_property_cells(usart, "dmas") or []
    names = dt_string_values(usart, "dma-names") or []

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
        "dma_names_tx_rx",
        sorted(names) == ["rx", "tx"],
        'dma-names = "tx", "rx" (the names the UART driver looks up)',
        str(names),
    )
    add(
        "dmas_count_matches_names",
        len(dmas) == len(names) == 2,
        "two dmas entries, one per dma-names entry",
        f"dmas={len(dmas)}, names={len(names)}",
    )
    add(
        "dmas_via_dmamux1",
        bool(dmas) and all(g and g[0] == "&dmamux1" for g in dmas),
        "each entry is <&dmamux1 channel request config>",
        str([g[:1] for g in dmas]),
    )

    for direction, (channel, request, config) in _WANT.items():
        entry = (
            dmas[names.index(direction)]
            if direction in names and names.index(direction) < len(dmas)
            else []
        )
        ok = (
            len(entry) == 4
            and dt_int(entry[1]) == channel
            and dt_int(entry[2]) == request
            and bool(re.search(config, entry[3]))
        )
        add(
            f"{direction}_channel{channel}_request{request}",
            ok,
            f"{direction}: <&dmamux1 {channel} {request} ...{direction.upper()} config>",
            str(entry) if entry else "missing",
        )

    enabled = {ref: dt_node_status_okay(code, ref) for ref in ("&dma1", "&dmamux1")}
    add(
        "dma_controllers_enabled",
        all(enabled.values()),
        '&dma1 and &dmamux1 { status = "okay"; }',
        str(enabled),
    )
    add(
        "usart1_status_okay",
        dt_node_status_okay(code, "&usart1"),
        '&usart1 { status = "okay"; }',
        "",
    )
    return details
