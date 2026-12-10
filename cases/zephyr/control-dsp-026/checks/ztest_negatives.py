"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

from pathlib import Path

ORIGINAL = (Path(__file__).resolve().parent.parent / "context" / "main.c").read_text()

NEGATIVES = [
    {
        "name": "original_unfixed",
        "description": "the file from the bug report, unchanged",
        "mutation": lambda code: ORIGINAL,
    },
    {
        "name": "only_integrator_fixed",
        "description": "does the integrator update in 64 bits but the P+I sum in 32",
        "mutation": lambda code: code.replace(
            "int64_t out = ((int64_t)err * KP_Q16 + integ) >> 16;",
            "int32_t out = (err * KP_Q16 + integ) >> 16;",
        ),
    },
    {
        "name": "only_sum_fixed",
        "description": "widens the P+I sum but keeps the 32-bit integrator update",
        "mutation": lambda code: code.replace(
            "int64_t i = (int64_t)integ + (int64_t)err * KI_Q16;",
            "int64_t i = (int32_t)(integ + err * KI_Q16);",
        ),
    },
    {
        "name": "cast_after_overflow",
        "description": "casts the already-overflowed 32-bit product sum to 64 bits",
        "mutation": lambda code: code.replace(
            "int64_t out = ((int64_t)err * KP_Q16 + integ) >> 16;",
            "int64_t out = (int64_t)(int32_t)(err * KP_Q16 + integ) >> 16;",
        ),
    },
    {
        "name": "integrator_unclamped",
        "description": "drops the integrator limit (winds up), clamping only the output",
        "mutation": lambda code: code.replace(
            "\tif (i > INTEG_MAX) {\n\t\ti = INTEG_MAX;\n\t} else if (i < -INTEG_MAX) {\n\t\ti = -INTEG_MAX;\n\t}\n\tinteg = (int32_t)i;",
            "\tstatic int64_t wide;\n\n\twide += (int64_t)err * KI_Q16;\n\tinteg = (int32_t)CLAMP(wide, INT32_MIN, INT32_MAX);\n\ti = wide;",
        ).replace(
            "int64_t out = ((int64_t)err * KP_Q16 + integ) >> 16;",
            "int64_t out = ((int64_t)err * KP_Q16 + i) >> 16;",
        ),
    },
]
