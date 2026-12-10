"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and make the hidden tests fail;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "int32_accumulator",
        "description": "32-bit accumulator: 64 full-scale taps overflow and wrap",
        "mutation": lambda code: code.replace("\tint64_t acc = 0;", "\tint32_t acc = 0;"),
    },
    {
        "name": "truncate_instead_of_round",
        "description": "plain >> 15 without adding half an LSB",
        "mutation": lambda code: code.replace(
            "\tacc = (acc + (1 << 14)) >> 15;", "\tacc = acc >> 15;"
        ),
    },
    {
        "name": "division_rounds_toward_zero",
        "description": "/ 32768 instead of an arithmetic shift: negative sums round the wrong way",
        "mutation": lambda code: code.replace(
            "\tacc = (acc + (1 << 14)) >> 15;", "\tacc = (acc + (1 << 14)) / (1 << 15);"
        ),
    },
    {
        "name": "positive_overflow_wraps",
        "description": "only the negative side saturates; -1.0 * -1.0 wraps to -32768",
        "mutation": lambda code: code.replace(
            "\tif (acc > INT16_MAX) {\n\t\treturn INT16_MAX;\n\t}\n", ""
        ),
    },
    {
        "name": "delay_line_walked_backwards",
        "description": "h[0] applied to the newest sample but the walk goes forward through the ring (wrong tap order)",
        "mutation": lambda code: code.replace(
            "\t\tidx = (idx == 0) ? fir_taps - 1 : idx - 1;", "\t\tidx = (idx + 1) % fir_taps;"
        ),
    },
    {
        "name": "init_keeps_old_history",
        "description": "fir_init() swaps coefficients but leaves the old samples in the delay line",
        "mutation": lambda code: code.replace(
            "\tfir_taps = num_taps;\n\tfir_reset();\n", "\tfir_taps = num_taps;\n"
        ),
    },
    {
        "name": "round_each_product",
        "description": "rounds every product to Q15 before summing (q15 multiply per tap) instead of one rounding of the exact sum",
        "mutation": lambda code: code.replace(
            "\t\tacc += (int32_t)fir_coeffs[k] * fir_delay[idx];",
            "\t\tacc += (((int64_t)fir_coeffs[k] * fir_delay[idx] + (1 << 14)) >> 15) << 15;",
        ),
    },
]
