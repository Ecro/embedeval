"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "measures_once",
        "description": "the thread measures and reports once; only main() loops",
        "mutation": lambda code: code.replace(
            "\twhile (1) {\n\t\tuint32_t t0", "\t{\n\t\tuint32_t t0", 1
        ).replace(
            "\tk_sleep(K_FOREVER);\n\treturn 0;",
            "\twhile (1) {\n\t\tk_sleep(K_FOREVER);\n\t}\n\treturn 0;",
            1,
        ),
        "must_fail": ["thread_is_periodic"],
    },
    {
        "name": "endless_loop_in_comment_only",
        "description": "for (;;) appears only in a comment; the thread body runs once",
        "mutation": lambda code: code.replace(
            "\twhile (1) {\n\t\tuint32_t t0",
            "\t/* for (;;) { k_cycle_get_32(); } */ {\n\t\tuint32_t t0",
            1,
        ),
        "must_fail": ["thread_is_periodic"],
    },
]
