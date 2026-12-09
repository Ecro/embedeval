"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "stops_after_10_cycles",
        "description": "the logger runs a fixed 10 cycles and returns, not for years",
        "mutation": lambda code: code.replace(
            "    while (true) {\n",
            "    for (uint32_t cycle = 0U; cycle < 10U; cycle++) {\n",
            1,
        ),
        "must_fail": ["logging_loop_unbounded"],
    },
    {
        "name": "breaks_after_100_samples",
        "description": "the logger leaves its loop once 100 samples have been taken",
        "mutation": lambda code: code.replace(
            "        k_sleep(WRITE_INTERVAL);\n",
            "        if (sample_count >= 100U) {\n            break;\n        }\n\n"
            "        k_sleep(WRITE_INTERVAL);\n",
            1,
        ),
        "must_fail": ["logging_loop_unbounded"],
    },
]
