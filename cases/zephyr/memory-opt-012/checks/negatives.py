"""Negative tests for flash-efficient CRC-16 implementation.

Reference: cases/memory-opt-012/reference/main.c
Checks:    cases/memory-opt-012/checks/behavior.py

The reference:
  - Uses only integer types (uint8_t, uint16_t) — no float/double

The behavior checks used as mutation targets:
  no_floating_point    → no float / double keyword in stripped code

Mutation strategy
-----------------
* adds_floating_point  : inject a float variable into the CRC function
  → no_floating_point fails (float keyword triggers the regex)
"""

NEGATIVES = [
    {
        "name": "adds_floating_point",
        "description": (
            "float variable added to CRC function — Cortex-M0 lacks FPU; "
            "soft-float library routines bloat flash by several kB"
        ),
        # Insert a float declaration just after the opening brace of crc16_ccitt_calc.
        # The reference has 'uint16_t crc = CRC16_CCITT_INIT;' as first line in body.
        "mutation": lambda code: code.replace(
            "    uint16_t crc = CRC16_CCITT_INIT;",
            "    float scale = 1.0f; /* unnecessary FP */\n    uint16_t crc = CRC16_CCITT_INIT;",
        ),
        "must_fail": ["no_floating_point"],
    },
]
