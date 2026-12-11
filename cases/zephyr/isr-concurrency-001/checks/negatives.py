"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

import re


def _plain_indices(code: str) -> str:
    """Turn every atomic index access into a plain (volatile) load/store."""
    code = code.replace("atomic_t head;", "volatile uint32_t head;")
    code = code.replace("atomic_t tail;", "volatile uint32_t tail;")
    code = re.sub(r"atomic_set\(&([\w.]+),\s*([^;]+)\);", r"\1 = \2;", code)
    return re.sub(r"atomic_get\(&([\w.]+)\)", r"\1", code)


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
    {
        "name": "plain_volatile_indices",
        "description": "indices are plain volatile integers: no atomic op anywhere",
        "mutation": _plain_indices,
        "must_fail": ["uses_atomic_operations", "atomic_index_operations"],
    },
]
