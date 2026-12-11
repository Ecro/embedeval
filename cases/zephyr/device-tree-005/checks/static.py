"""Static checks for the multi-peripheral Device Tree overlay."""

from embedeval.check_utils import dt_node_bodies, scoped_contains, strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate overlay structure: braces and the three additions present."""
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

    present = {
        "&i2c0": bool(dt_node_bodies(code, "&i2c0")),
        "&spi1": bool(dt_node_bodies(code, "&spi1")),
        "ctrl-gpios": scoped_contains(code, "ctrl-gpios", scope="code_only"),
    }
    details.append(
        CheckDetail(
            check_name="all_three_additions_present",
            passed=all(present.values()),
            expected="&i2c0, &spi1 and a ctrl-gpios property",
            actual=str(present),
            check_type="constraint",
        )
    )
    return details
