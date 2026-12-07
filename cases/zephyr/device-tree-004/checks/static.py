"""Static checks for the CAN controller + transceiver Device Tree overlay."""

import re

from embedeval.check_utils import dt_node_bodies, strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate overlay structure: braces, &fdcan1, a transceiver node."""
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    opens, closes = code.count("{"), code.count("}")
    details.append(
        CheckDetail(
            check_name="braces_balanced",
            passed=opens == closes and opens > 0,
            expected="Matching opening/closing braces",
            actual=f"open={opens}, close={closes}",
            check_type="syntax",
        )
    )

    has_fdcan1 = bool(dt_node_bodies(code, "&fdcan1"))
    details.append(
        CheckDetail(
            check_name="fdcan1_node_referenced",
            passed=has_fdcan1,
            expected="&fdcan1 { ... } (the board's CAN controller label)",
            actual="present" if has_fdcan1 else "missing",
            check_type="constraint",
        )
    )

    has_xcvr = bool(re.search(r'compatible\s*=\s*"microchip,mcp2562fd"', code))
    details.append(
        CheckDetail(
            check_name="transceiver_node_present",
            passed=has_xcvr,
            expected='a node with compatible "microchip,mcp2562fd"',
            actual="present" if has_xcvr else "missing",
            check_type="constraint",
        )
    )
    return details
