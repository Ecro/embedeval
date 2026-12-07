"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "fixed_block_size",
        "description": "block size is the demo buffer size, not len",
        "mutation": lambda code: code.replace(
            ".block_size = len,", ".block_size = TRANSFER_SIZE,"
        ),
    },
    {
        "name": "returns_before_completion",
        "description": "starts the transfer and returns without waiting",
        "mutation": lambda code: code.replace(
            "ret = k_sem_take(&dma_sem, K_SECONDS(1));", "ret = 0;"
        ),
    },
    {
        "name": "direction_reversed",
        "description": "source and destination addresses swapped",
        "mutation": lambda code: code.replace(
            ".source_address = (uintptr_t)src,\n\t\t.dest_address = (uintptr_t)dst,",
            ".source_address = (uintptr_t)dst,\n\t\t.dest_address = (uintptr_t)src,",
        ),
    },
    {
        "name": "one_byte_short",
        "description": "transfers len - 1 bytes",
        "mutation": lambda code: code.replace(
            ".block_size = len,", ".block_size = len - 1,"
        ),
    },
]
