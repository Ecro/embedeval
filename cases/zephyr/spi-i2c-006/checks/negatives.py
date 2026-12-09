"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "timeout_is_k_forever",
        "description": "the read timeout is K_FOREVER, so a stretching sensor can hang the bus",
        "mutation": lambda code: code.replace(
            "#define READ_DEADLINE   K_MSEC(100)",
            "#define READ_DEADLINE   K_MSEC(100)\nstatic k_timeout_t read_timeout = K_FOREVER;",
        ),
        "must_fail": ["no_k_forever_timeout"],
    },
    {
        "name": "retry_wait_forever",
        "description": "the retry back-off waits forever instead of a bounded delay",
        "mutation": lambda code: code.replace(
            "k_msleep(RETRY_DELAY_MS);", "k_sleep(K_FOREVER);"
        ),
        "must_fail": ["no_k_forever_timeout"],
    },
    {
        "name": "retry_count_without_deadline",
        "description": "the loop retries a fixed number of times and never looks at the clock, so the read is not bounded by the 100 ms deadline",
        "mutation": lambda code: code.replace(
            "\tint ret;\n\n\twhile (!sys_timepoint_expired(deadline)) {",
            "\tint ret;\n\n\t(void)deadline;\n\tfor (int i = 0; i < 3; i++) {",
        ),
        "must_fail": ["retry_loop_bounded_by_deadline"],
    },
    {
        "name": "deadline_one_second",
        "description": "the deadline is 1000 ms instead of the 100 ms the prompt asks for",
        "mutation": lambda code: code.replace(
            "#define READ_DEADLINE   K_MSEC(100)", "#define READ_DEADLINE   K_MSEC(1000)"
        ),
        "must_fail": ["deadline_is_100ms"],
    },
    {
        "name": "deadline_returns_eio",
        "description": "an expired deadline is reported as -EIO, not -ETIMEDOUT",
        "mutation": lambda code: code.replace("\treturn -ETIMEDOUT;", "\treturn -EIO;"),
        "must_fail": ["returns_etimedout_on_deadline"],
    },
    {
        "name": "read_failure_returns_zero",
        "description": "main() prints the timed-out read but returns 0",
        "mutation": lambda code: code.replace(
            "(clock stretching timeout)\\n\", ret);\n\t\treturn ret;",
            "(clock stretching timeout)\\n\", ret);\n\t\treturn 0;",
        ),
        "must_fail": ["read_failure_returned_from_main"],
    },
    {
        "name": "deadline_returns_zero",
        "description": "the read helper returns 0 (success) when the deadline passes",
        "mutation": lambda code: code.replace("\treturn -ETIMEDOUT;", "\treturn 0;"),
        "must_fail": ["returns_etimedout_on_deadline"],
    },
    {
        "name": "single_attempt",
        "description": "the read is attempted once; a failed read is never retried",
        "mutation": lambda code: code.replace(
            "while (!sys_timepoint_expired(deadline)) {",
            "if (!sys_timepoint_expired(deadline)) {",
        ),
        "must_fail": ["retry_loop_bounded_by_deadline"],
    },
]
