"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "full_check_off_by_one",
        "description": "accepts one item past full, overwriting the oldest",
        "mutation": lambda code: code.replace(
            "if ((uint32_t)(w - r) >= QUEUE_SIZE) {", "if ((uint32_t)(w - r) > QUEUE_SIZE) {"
        ),
    },
    {
        "name": "pop_ignores_empty",
        "description": "pop never reports an empty queue",
        "mutation": lambda code: code.replace("\tif (r == w) {\n\t\treturn -1; /* empty */", "\tif (0) {\n\t\treturn -1; /* empty */"),
    },
    {
        "name": "pop_does_not_advance",
        "description": "pop reads but never advances read_idx",
        "mutation": lambda code: code.replace(
            "atomic_set(&q->read_idx, r + 1);", "atomic_set(&q->read_idx, r);"
        ),
    },
    {
        "name": "wrong_mask",
        "description": "masks with SIZE/2-1, reusing half the slots",
        "mutation": lambda code: code.replace(
            "#define QUEUE_MASK (QUEUE_SIZE - 1)", "#define QUEUE_MASK (QUEUE_SIZE / 2 - 1)"
        ),
    },
]
