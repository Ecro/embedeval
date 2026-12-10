"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "link_timeout_modulo_2_32",
        "description": "wrap-safe 32-bit difference (now - last) only: after an outage of a "
        "whole number of counter wraps the link reads as up",
        "mutation": lambda code: code.replace(
            "return have_rx && (now - last_rx_us) < LINK_TIMEOUT_US;",
            "return have_rx && (uint32_t)(now - last_rx_us) < LINK_TIMEOUT_US;",
        ),
    },
    {
        "name": "link_deadline_compare_wraps",
        "description": "link timeout as 32-bit now < last + 500 ms: wrong whenever the "
        "deadline wraps",
        "mutation": lambda code: code.replace(
            "return have_rx && (now - last_rx_us) < LINK_TIMEOUT_US;",
            "return have_rx && (uint32_t)now < (uint32_t)last_rx_us + (uint32_t)LINK_TIMEOUT_US;",
        ),
    },
    {
        "name": "heartbeat_deadline_compare_wraps",
        "description": "heartbeat due when 32-bit now >= last + 1 s: fires early around a wrap",
        "mutation": lambda code: code.replace(
            "if (now - last_hb_us >= HEARTBEAT_US) {",
            "if ((uint32_t)now >= (uint32_t)last_hb_us + (uint32_t)HEARTBEAT_US) {",
        ),
    },
    {
        "name": "quiet_end_compare_wraps",
        "description": "quiet period checked with 32-bit now < end: ends at once when the "
        "end lies past a wrap",
        "mutation": lambda code: code.replace(
            "if (now < quiet_until_us) {",
            "if ((uint32_t)now < (uint32_t)quiet_until_us) {",
        ),
    },
    {
        "name": "last_frame_time_zero_at_boot",
        "description": "no 'no frame yet' state: the last frame time starts at 0, so the "
        "link reads as up after boot when the counter is small",
        "mutation": lambda code: code.replace(
            "\thave_rx = false;\n\tlast_rx_us = 0;", "\thave_rx = true;\n\tlast_rx_us = 0;"
        ),
    },
]
