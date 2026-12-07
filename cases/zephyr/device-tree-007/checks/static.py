"""Static checks for the USART kernel clock Device Tree overlay."""

from embedeval.check_utils import dt_node_bodies, strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate overlay structure: braces and an &usart1 block."""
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
    found = bool(dt_node_bodies(code, "&usart1"))
    details.append(
        CheckDetail(
            check_name="usart1_node_referenced",
            passed=found,
            expected="&usart1 { ... }",
            actual="present" if found else "missing",
            check_type="constraint",
        )
    )
    return details
