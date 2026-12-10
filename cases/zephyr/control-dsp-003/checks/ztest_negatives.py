"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and make the hidden tests fail;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

_LOAD = "\t\tema_acc = (int32_t)sample * ((int32_t)1 << ema_shift);\n"
_UPDATE = (
    "\tema_acc += (int32_t)sample - (ema_acc >> ema_shift);\n"
    "\treturn (int16_t)(ema_acc >> ema_shift);"
)

NEGATIVES = [
    {
        "name": "classic_truncation_dead_band",
        "description": "y += (x - y) >> shift: stalls up to 2^shift-1 LSB below a rising input",
        "mutation": lambda code: code.replace(_LOAD, "\t\tema_acc = sample;\n").replace(
            _UPDATE,
            "\tema_acc += ((int32_t)sample - ema_acc) >> ema_shift;\n"
            "\treturn (int16_t)ema_acc;",
        ),
    },
    {
        "name": "rounded_output_floored_feedback",
        "description": "rounds the output but feeds back the floored value: settles 1 LSB high after a falling step",
        "mutation": lambda code: code.replace(
            "\treturn (int16_t)(ema_acc >> ema_shift);",
            "\treturn (int16_t)((ema_acc + ((1 << ema_shift) >> 1)) >> ema_shift);",
        ),
    },
    {
        "name": "int16_delta",
        "description": "computes x - y in int16_t: a full-scale jump wraps",
        "mutation": lambda code: code.replace(
            "\tema_acc += (int32_t)sample - (ema_acc >> ema_shift);",
            "\tema_acc += (int16_t)(sample - (ema_acc >> ema_shift));",
        ),
    },
    {
        "name": "q16_state_overflows",
        "description": "state kept with 16 fractional bits in int32_t: (x << 16) - y overflows on full-scale jumps",
        "mutation": lambda code: code.replace(
            _LOAD, "\t\tema_acc = (int32_t)sample * 65536;\n"
        ).replace(
            _UPDATE,
            "\tema_acc += ((int32_t)sample * 65536 - ema_acc) >> ema_shift;\n"
            "\treturn (int16_t)((ema_acc + 32768) >> 16);",
        ),
    },
    {
        "name": "starts_from_zero",
        "description": "ignores the initialisation rule: the filter starts at 0 and ramps up",
        "mutation": lambda code: code.replace(
            _LOAD + "\t\tema_loaded = true;\n\t\treturn sample;\n",
            "\t\tema_loaded = true;\n",
        ),
    },
    {
        "name": "reset_keeps_state",
        "description": "ema_reset() zeroes the accumulator but the next sample is not loaded",
        "mutation": lambda code: code.replace(
            "\tema_acc = 0;\n\tema_loaded = false;\n", "\tema_acc = 0;\n"
        ),
    },
]
