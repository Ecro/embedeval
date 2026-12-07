"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "no_full_check",
        "description": "put never reports full and overwrites unread bytes",
        "mutation": lambda code: code.replace(
            "if (next_head == (uint32_t)atomic_get(&rb.tail)) {",
            "if (0) {",
        ),
    },
    {
        "name": "get_does_not_advance",
        "description": "get returns the oldest byte but never consumes it",
        "mutation": lambda code: code.replace(
            "\tatomic_set(&rb.tail, (tail + 1) % RING_BUF_SIZE);\n", ""
        ),
    },
    {
        "name": "no_wrap_on_get",
        "description": "the consumer index never wraps to 0",
        "mutation": lambda code: code.replace(
            "atomic_set(&rb.tail, (tail + 1) % RING_BUF_SIZE);",
            "atomic_set(&rb.tail, tail + 1 < RING_BUF_SIZE ? tail + 1 : tail);",
        ),
    },
    {
        "name": "capacity_too_small",
        "description": "holds 15 bytes instead of the required 63",
        "mutation": lambda code: code.replace(
            "#define RING_BUF_SIZE 64", "#define RING_BUF_SIZE 16"
        ),
    },
    {
        "name": "head_published_before_data",
        "description": "head moves before the byte is stored, and the store lands one slot late",
        "mutation": lambda code: code.replace(
            "\trb.buffer[head] = byte;\n\t/* publish the byte before moving head */\n"
            "\tatomic_set(&rb.head, next_head);",
            "\tatomic_set(&rb.head, next_head);\n\trb.buffer[next_head] = byte;",
        ),
    },
]
