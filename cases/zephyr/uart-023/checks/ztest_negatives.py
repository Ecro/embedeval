"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

from pathlib import Path

ORIGINAL = (Path(__file__).resolve().parent.parent / "context" / "main.c").read_text()

NEGATIVES = [
    {
        "name": "original_unfixed",
        "description": "the file from the bug report, unchanged",
        "mutation": lambda code: ORIGINAL,
    },
    {
        "name": "only_head_wrap_fixed",
        "description": "fixes the head wrap but still lets the ring fill to "
        "TX_RING_SIZE bytes, where full looks empty",
        "mutation": lambda code: code.replace(
            "#define TX_RING_CAPACITY (TX_RING_SIZE - 1u)", "#define TX_RING_CAPACITY TX_RING_SIZE"
        ),
    },
    {
        "name": "only_capacity_fixed",
        "description": "keeps one slot free but leaves head == TX_RING_SIZE when a "
        "frame ends exactly at the end of the ring",
        "mutation": lambda code: code.replace(
            "if (h >= TX_RING_SIZE) {", "if (h > TX_RING_SIZE) {"
        ),
    },
    {
        "name": "split_copy_off_by_one",
        "description": "the first part of a wrapping copy stops one byte short of the end",
        "mutation": lambda code: code.replace(
            "size_t first = TX_RING_SIZE - h;", "size_t first = TX_RING_SIZE - h - 1u;"
        ),
    },
    {
        "name": "full_check_off_by_one",
        "description": "rejects a frame only when it is larger than the free space plus one",
        "mutation": lambda code: code.replace(
            "if (len > TX_RING_CAPACITY - ring_used()) {",
            "if (len > TX_RING_CAPACITY - ring_used() + 1u) {",
        ),
    },
]
