"""Static checks for the uart0 pin control Device Tree overlay."""

from embedeval.check_utils import dt_node_bodies, strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate overlay structure: braces, &pinctrl and &uart0 blocks."""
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
    for ref in ("&pinctrl", "&uart0"):
        found = bool(dt_node_bodies(code, ref))
        details.append(
            CheckDetail(
                check_name=f"{ref[1:]}_node_referenced",
                passed=found,
                expected=f"{ref} {{ ... }}",
                actual="present" if found else "missing",
                check_type="constraint",
            )
        )
    return details
