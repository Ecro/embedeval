"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "status_ignored",
        "description": "callback signals completion without looking at status",
        "mutation": lambda code: code.replace(
            "\tif (status != 0) {\n\t\tdma_error = status;\n\t\tdma_stop(dev, channel);\n\t} else {\n\t\tk_sem_give(&dma_sem);\n\t}",
            "\tk_sem_give(&dma_sem);",
        ),
    },
    {
        "name": "error_flag_boolean",
        "description": "records 1 instead of the status",
        "mutation": lambda code: code.replace(
            "\t\tdma_error = status;", "\t\tdma_error = 1;"
        ),
    },
    {
        "name": "short_transfer",
        "description": "block size is half the buffer",
        "mutation": lambda code: code.replace(
            ".block_size     = TRANSFER_SIZE,", ".block_size     = TRANSFER_SIZE / 2,"
        ),
    },
    {
        "name": "no_wait_for_completion",
        "description": "verifies without waiting for the callback",
        "mutation": lambda code: code.replace(
            "ret = k_sem_take(&dma_sem, K_SECONDS(1));", "ret = 0;"
        ),
    },
]
