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
    {
        "name": "no_test_buffer",
        "description": (
            "CRC computed over a single scalar instead of a test buffer — the "
            "char/int8_t array acceptance must not accept a non-array"
        ),
        "mutation": lambda code: code.replace(
            "    static const uint8_t test_buf[TEST_BUF_SIZE] = {\n"
            "        0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38,\n"
            "        0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40,\n"
            "    };\n",
            "    static const char test_byte = 0x31;\n",
            1,
        ).replace(
            "crc16_ccitt_calc(test_buf, TEST_BUF_SIZE)",
            "crc16_ccitt_calc((const uint8_t *)&test_byte, 1)",
            1,
        ),
        "must_fail": ["test_buffer_present"],
    },
]
