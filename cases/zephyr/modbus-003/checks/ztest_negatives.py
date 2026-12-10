"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "ten_bit_characters",
        "description": "character time computed for 8N1 (10 bits) instead of the RTU 11-bit character",
        "mutation": lambda code: code.replace(
            "*t15 = (uint32_t)((16500000ULL + baud - 1U) / baud);",
            "*t15 = (uint32_t)((15000000ULL + baud - 1U) / baud);",
        ).replace(
            "*t35 = (uint32_t)((38500000ULL + baud - 1U) / baud);",
            "*t35 = (uint32_t)((35000000ULL + baud - 1U) / baud);",
        ),
    },
    {
        "name": "no_fixed_high_baud_values",
        "description": "t1.5/t3.5 always computed from the baud rate (no 750/1750 us above 19200)",
        "mutation": lambda code: code.replace(
            "if (baud > MB_FIXED_BAUD_LIMIT) {", "if (0) {"
        ),
    },
    {
        "name": "fixed_values_from_19200",
        "description": "fixed 750/1750 us used at 19200 baud too",
        "mutation": lambda code: code.replace(
            "if (baud > MB_FIXED_BAUD_LIMIT) {", "if (baud >= MB_FIXED_BAUD_LIMIT) {"
        ),
    },
    {
        "name": "late_byte_starts_new_frame",
        "description": "a t1.5 violation drops the bytes so far and starts a new frame with the late byte",
        "mutation": lambda code: code.replace(
            "\t} else if (state == RX_RECEPTION && gap > t15_us) {\n\t\tframe_nok = true;\n\t}",
            "\t} else if (state == RX_RECEPTION && gap > t15_us) {\n\t\treset_frame();\n\t}",
        ),
    },
    {
        "name": "tick_past_t15_breaks_frame",
        "description": "a timer tick after t1.5 with no character marks the frame bad",
        "mutation": lambda code: code.replace(
            "void mb_rx_tick(uint32_t now_us)\n{\n",
            "void mb_rx_tick(uint32_t now_us)\n{\n"
            "\tif (state == RX_RECEPTION && (uint32_t)(now_us - last_us) > t15_us) {\n"
            "\t\tframe_nok = true;\n\t}\n",
        ),
    },
    {
        "name": "no_initial_state",
        "description": "receiver starts idle at power-up instead of waiting for t3.5 of silence",
        "mutation": lambda code: code.replace(
            "\tstate = RX_INITIAL;\n\tlast_us = now_us;", "\tstate = RX_IDLE;\n\tlast_us = now_us;"
        ),
    },
    {
        "name": "t15_boundary_inclusive",
        "description": "a silence of exactly t1.5 breaks the frame",
        "mutation": lambda code: code.replace(
            "state == RX_RECEPTION && gap > t15_us", "state == RX_RECEPTION && gap >= t15_us"
        ),
    },
    {
        "name": "t35_boundary_exclusive",
        "description": "tick needs more than t3.5 of silence to end a frame",
        "mutation": lambda code: code.replace(
            "(uint32_t)(now_us - last_us) >= t35_us", "(uint32_t)(now_us - last_us) > t35_us"
        ),
    },
    {
        "name": "signed_gap_breaks_on_wrap",
        "description": "gap computed as a signed 64-bit difference, negative across the counter wrap",
        "mutation": lambda code: code.replace(
            "uint32_t gap = t_us - last_us;", "int64_t gap = (int64_t)t_us - (int64_t)last_us;"
        ),
    },
    {
        "name": "overlong_frame_truncated",
        "description": "a frame over 256 bytes is delivered truncated instead of discarded",
        "mutation": lambda code: code.replace(
            "frame_nok = true; /* longer than an RTU frame may be */", "(void)0;"
        ),
    },
]
