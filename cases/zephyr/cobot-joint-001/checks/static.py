"""Static checks for cobot-joint-001 (CiA 402 drive state machine module)."""

import re

from embedeval.check_utils import blank_comments, function_bodies
from embedeval.models import CheckDetail

API_FUNCTIONS = (
    "cia402_init",
    "cia402_process_controlword",
    "cia402_raise_fault",
    "cia402_fault_reaction_done",
    "cia402_statusword",
    "cia402_power_enabled",
    "cia402_brake_released",
)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = blank_comments(generated_code)

    has_header = bool(re.search(r'#\s*include\s*"cia402\.h"', code))
    details.append(
        CheckDetail(
            check_name="cia402_header_included",
            passed=has_header,
            expected='#include "cia402.h" (harness-provided interface)',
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
            expected="all 7 cia402_* functions from cia402.h defined",
            actual="all defined" if not missing else f"missing: {missing}",
            check_type="exact_match",
        )
    )

    # The harness owns main(); a second definition fails to link.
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
