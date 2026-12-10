"""Static checks for control-dsp-003 (integer EMA).

The hidden Ztest suite grades the filter's behaviour. The one prompt rule it
cannot observe is "integer arithmetic only (no float or double)": a
floating-point EMA rounded to int16_t can pass every runtime test, but the
target has no FPU.
"""

import re

from embedeval.check_utils import strip_comments, strip_string_literals
from embedeval.models import CheckDetail

_FLOAT_TYPE = re.compile(r"\b(?:float|double|_Float(?:16|32|64|128)x?)\b")
_FLOAT_LITERAL = re.compile(
    r"(?<![\w.])(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?[fFlL]?(?![\w.])"
)


def run_checks(generated_code: str) -> list[CheckDetail]:
    code = strip_string_literals(strip_comments(generated_code))
    found = _FLOAT_TYPE.findall(code) + _FLOAT_LITERAL.findall(code)
    return [
        CheckDetail(
            check_name="integer_arithmetic_only",
            passed=not found,
            expected="no float/double types or floating-point literals",
            actual="integer only" if not found else f"floating point used: {sorted(set(found))[:5]}",
            check_type="exact_match",
        )
    ]
