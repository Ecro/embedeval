"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* float_state : the EMA kept in a float and rounded on output; it passes the
  runtime tests but breaks the "integer arithmetic only" rule (no FPU).
"""

NEGATIVES = [
    {
        "name": "float_state",
        "description": "keeps the filter state in a float",
        "mutation": lambda code: code.replace(
            "\tema_acc += (int32_t)sample - (ema_acc >> ema_shift);\n"
            "\treturn (int16_t)(ema_acc >> ema_shift);",
            "\tfloat y = (float)ema_acc / (float)(1 << ema_shift);\n\n"
            "\ty += ((float)sample - y) / (float)(1 << ema_shift);\n"
            "\tema_acc = (int32_t)(y * (float)(1 << ema_shift) + 0.5f);\n"
            "\treturn (int16_t)(ema_acc >> ema_shift);",
        ),
        "must_fail": ["integer_arithmetic_only"],
    },
    {
        "name": "double_literal_scaling",
        "description": "scales by a double constant (alpha written as 0.0625)",
        "mutation": lambda code: code.replace(
            "\tema_acc += (int32_t)sample - (ema_acc >> ema_shift);",
            "\tema_acc += (int32_t)((sample - (ema_acc >> ema_shift)) * 1.0);",
        ),
        "must_fail": ["integer_arithmetic_only"],
    },
]
