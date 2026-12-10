"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

from pathlib import Path

ORIGINAL = (Path(__file__).resolve().parent.parent / "context" / "main.c").read_text()

RELEASE = """		/* no transfer runs and no completion will come: release the engine */
		k_sem_give(&tx_idle);
"""

NEGATIVES = [
    {
        "name": "original_unfixed",
        "description": "the file from the bug report, unchanged",
        "mutation": lambda code: ORIGINAL,
    },
    {
        "name": "only_error_path_fixed",
        "description": "releases the token on a DMA error but keeps the zero-copy "
        "path for large messages",
        "mutation": lambda code: ORIGINAL.replace(
            "\t\ttx_errors++;\n", "\t\tk_sem_give(&tx_idle);\n\t\ttx_errors++;\n"
        ),
    },
    {
        "name": "token_leaked_on_error",
        "description": "copies every message but still leaks the transfer token when "
        "dma_uart_start() fails",
        "mutation": lambda code: code.replace(RELEASE, ""),
    },
    {
        "name": "copy_before_waiting",
        "description": "copies the message into tx_buf before waiting for the previous "
        "transfer, overwriting the buffer the DMA engine is still reading",
        "mutation": lambda code: code.replace(
            "\t/* tx_buf is ours: the previous transfer has completed */\n\tmemcpy(tx_buf, data, len);\n",
            "",
        ).replace(
            "\tif (k_sem_take(&tx_idle, K_MSEC(UPLINK_WAIT_MS)) != 0) {",
            "\tmemcpy(tx_buf, data, len);\n\n\tif (k_sem_take(&tx_idle, K_MSEC(UPLINK_WAIT_MS)) != 0) {",
        ),
    },
    {
        "name": "release_twice_on_error",
        "description": "gives the token back on the error path and again unconditionally "
        "after starting, so a second transfer starts while one is running",
        "mutation": lambda code: code.replace(
            "\t\treturn ret;\n\t}\n\treturn 0;\n}",
            "\t\treturn ret;\n\t}\n\tk_sem_give(&tx_idle);\n\treturn 0;\n}",
        ),
    },
]
