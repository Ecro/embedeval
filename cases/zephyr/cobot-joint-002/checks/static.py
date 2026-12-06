"""Static checks for cobot-joint-002 (cascaded joint controller module)."""

import re

from embedeval.check_utils import blank_comments, function_bodies
from embedeval.models import CheckDetail

API_FUNCTIONS = ("joint_ctrl_init", "joint_ctrl_reset", "joint_ctrl_update")


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = blank_comments(generated_code)

    has_header = bool(re.search(r'#\s*include\s*"joint_ctrl\.h"', code))
    details.append(
        CheckDetail(
            check_name="joint_ctrl_header_included",
            passed=has_header,
            expected='#include "joint_ctrl.h" (harness-provided interface)',
            actual="present" if has_header else "missing",
            check_type="exact_match",
        )
    )

    defined = {name for name, _body in function_bodies(generated_code)}
    missing = [fn for fn in API_FUNCTIONS if fn not in defined]
    details.append(
        CheckDetail(
            check_name="all_api_functions_defined",
            passed=not missing,
            expected="joint_ctrl_init/reset/update defined",
            actual="all defined" if not missing else f"missing: {missing}",
            check_type="exact_match",
        )
    )

    defines_main = "main" in defined
    details.append(
        CheckDetail(
            check_name="no_main_defined",
            passed=not defines_main,
            expected="module only — harness provides main()",
            actual="main() defined" if defines_main else "no main()",
            check_type="constraint",
        )
    )

    return details
