"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "timeout_is_k_forever",
        "description": "the read timeout is K_FOREVER, so a stretching sensor can hang the bus",
        "mutation": lambda code: code.replace(
            "#define READ_TIMEOUT  K_MSEC(100)",
            "#define READ_TIMEOUT  K_MSEC(100)\nstatic k_timeout_t read_timeout = K_FOREVER;",
        ),
        "must_fail": ["no_k_forever_timeout"],
    },
    {
        "name": "retry_wait_forever",
        "description": "the retry back-off waits forever instead of a bounded delay",
        "mutation": lambda code: code.replace(
            "k_sleep(K_MSEC(10));", "k_sleep(K_FOREVER);"
        ),
        "must_fail": ["no_k_forever_timeout"],
    },
]
