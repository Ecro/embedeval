"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "publish_before_write",
        "description": "rb_put advances head before storing the byte",
        "mutation": lambda code: code.replace(
            "\trb.buffer[head] = byte;\n\t/* publish the byte before moving head */\n"
            "\tatomic_set(&rb.head, next_head);",
            "\tatomic_set(&rb.head, next_head);\n\trb.buffer[head] = byte;",
            1,
        ),
        "must_fail": ["slot_access_before_index_publish"],
    },
    {
        "name": "release_before_read",
        "description": "rb_get advances tail before copying the byte out",
        "mutation": lambda code: code.replace(
            "\t*byte = rb.buffer[tail];\n"
            "\tatomic_set(&rb.tail, (tail + 1) % RING_BUF_SIZE);",
            "\tatomic_set(&rb.tail, (tail + 1) % RING_BUF_SIZE);\n"
            "\t*byte = rb.buffer[tail];",
            1,
        ),
        "must_fail": ["slot_access_before_index_publish"],
    },
]
