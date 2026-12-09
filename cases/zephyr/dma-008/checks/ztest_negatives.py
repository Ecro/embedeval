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
    # --- error paths (test_dma_faults.c) ---
    {
        "name": "status_not_stored",
        "description": "a fixed -EIO is stored instead of the status",
        "mutation": lambda code: code.replace(
            "\t\tdma_error = status;", "\t\tdma_error = -EIO;"
        ),
    },
    {
        "name": "only_negative_status",
        "description": "positive non-zero statuses are treated as completion",
        "mutation": lambda code: code.replace(
            "\tif (status != 0) {\n\t\tdma_error = status;",
            "\tif (status < 0) {\n\t\tdma_error = status;",
        ),
    },
    {
        "name": "signal_on_error",
        "description": "the completion semaphore is given on error too",
        "mutation": lambda code: code.replace(
            "\t\tdma_stop(dev, channel);\n\t} else {\n\t\tk_sem_give(&dma_sem);\n\t}",
            "\t\tdma_stop(dev, channel);\n\t}\n\tk_sem_give(&dma_sem);",
        ),
    },
    {
        "name": "error_returns_zero",
        "description": "the error path prints but returns 0",
        "mutation": lambda code: code.replace(
            'printk("DMA error: %d\\n", dma_error);\n\t\treturn dma_error;',
            'printk("DMA error: %d\\n", dma_error);\n\t\treturn 0;',
        ),
    },
]
