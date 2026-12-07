"""Verify a devicetree overlay against a real board and Zephyr's bindings.

Device-tree cases ask for an ``.overlay``. Until 2026-12 they were graded by
regex alone, so a reference that Zephyr rejects rewarded every model that
repeated it: a ``bosch,bme280`` node with ``int-gpios`` (the BME280 binding
has no interrupt), a ``flash0`` label that collides with the SoC's internal
flash, a CAN transceiver child the binding does not allow, and node labels
(``can0``, ``dma0``, ``&rcc``) that no single board has. Configuring a stub
application with the overlay on the case's board makes Zephyr's devicetree
tooling the judge: the overlay is merged into the board's devicetree, every
label and phandle must resolve, and every node with a binding must satisfy it
(declared properties only, right types and cell counts, required properties
present, ``pinctrl-names`` matching the ``pinctrl-N`` states).

What it cannot see: whether the hardware description is *true* (the pin a
signal is really wired to, a DMA request line, which clock is enabled). The
case's L3 checks cover what the prompt asks for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_DEVICETREE_BOARD = "nrf52840dk/nrf52840"

# Printed once edtlib has accepted the merged devicetree and generated headers.
DEVICETREE_DONE_MARKER = "Generated devicetree_generated.h"
_ERROR_RE = re.compile(r"^devicetree error: (.+)$", re.MULTILINE)
_WORKSPACE_PATH_RE = re.compile(r"/workspace/app\.overlay")
_BUILD_PATH_RE = re.compile(r"/tmp/\S*?/zephyr/zephyr\.dts\.pre")


@dataclass
class DevicetreeDiagnostics:
    """What one configure run said about the overlay."""

    done: bool = False
    errors: list[str] = field(default_factory=list)


def parse_devicetree_log(log: str) -> DevicetreeDiagnostics:
    """Extract the devicetree verdict from a ``west build --cmake-only`` log."""
    errors = []
    for message in _ERROR_RE.findall(log):
        message = _WORKSPACE_PATH_RE.sub("overlay", message.strip())
        message = _BUILD_PATH_RE.sub("merged devicetree", message)
        errors.append(message)
    return DevicetreeDiagnostics(done=DEVICETREE_DONE_MARKER in log, errors=errors)


def judge_devicetree(diag: DevicetreeDiagnostics) -> list[str]:
    """Return one problem per defect; an empty list means the overlay is valid."""
    if diag.errors:
        return list(diag.errors)
    if not diag.done:
        return ["devicetree was never generated (configure failed before it)"]
    return []
