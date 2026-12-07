"""Static checks for the SPI NOR flash Device Tree overlay."""

import re

from embedeval.check_utils import dt_node_bodies, strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate overlay structure: balanced braces, spi1 reference, child node."""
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

    spi1 = dt_node_bodies(code, "&spi1")
    details.append(
        CheckDetail(
            check_name="spi_bus_referenced",
            passed=bool(spi1),
            expected="&spi1 { ... } node reference",
            actual="present" if spi1 else "missing",
            check_type="constraint",
        )
    )

    has_child = any(re.search(r"[\w,-]+@\w+\s*\{", body) for body in spi1)
    details.append(
        CheckDetail(
            check_name="flash_child_under_spi1",
            passed=has_child,
            expected="flash node (name@unit) inside &spi1",
            actual="present" if has_child else "missing",
            check_type="constraint",
        )
    )
    return details
