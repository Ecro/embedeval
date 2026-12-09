"""Negative tests for DMA memory-to-memory transfer.

Reference: cases/dma-001/reference/main.c
Checks:    cases/dma-001/checks/behavior.py

The reference:
  - dma_config(dma_dev, DMA_CHANNEL, &dma_cfg) then dma_start(dma_dev, DMA_CHANNEL).
    config_before_start: config_pos < start_pos → passes.
  - struct dma_config has .channel_direction = MEMORY_TO_MEMORY.
    memory_to_memory_direction: 'MEMORY_TO_MEMORY' present → passes.

Mutation strategy
-----------------
* start_before_config : swaps the dma_config and dma_start call blocks so
  dma_start appears first in the source. After the swap start_pos < config_pos
  → config_before_start fails.

* wrong_direction : replaces MEMORY_TO_MEMORY with PERIPHERAL_TO_MEMORY.
  The check does a literal string search for 'MEMORY_TO_MEMORY' → fails when absent.
"""


def _remove_lines(code: str, pattern: str) -> str:
    """Remove all lines containing *pattern*."""
    return "\n".join(line for line in code.splitlines() if pattern not in line)


NEGATIVES = [
    {
        "name": "start_before_config",
        "description": (
            "dma_start called before dma_config — DMA channel launched with "
            "uninitialised configuration, causing undefined transfer behaviour"
        ),
        # The check compares: config_pos = code.find('dma_config('), start_pos = code.find('dma_start(').
        # Inserting a dma_start call on a new line immediately before dma_config makes
        # dma_start appear first → start_pos < config_pos → config_before_start fails.
        "mutation": lambda code: code.replace(
            "\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);",
            "\tret = dma_start(dma_dev, DMA_CHANNEL); /* BUG: start before config */\n"
            "\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);",
            1,
        ),
        "must_fail": ["config_before_start"],
    },
    {
        "name": "wrong_direction",
        "description": (
            "channel_direction changed from MEMORY_TO_MEMORY to PERIPHERAL_TO_MEMORY — "
            "wrong DMA direction for a pure memory copy operation"
        ),
        # Reference: .channel_direction = MEMORY_TO_MEMORY,
        # The check does 'MEMORY_TO_MEMORY' in generated_code → fails when replaced.
        "mutation": lambda code: code.replace(
            ".channel_direction = MEMORY_TO_MEMORY,",
            ".channel_direction = PERIPHERAL_TO_MEMORY,",
        ),
        "must_fail": ["memory_to_memory_direction"],
    },
    # --- Subtle ---
    {
        "name": "missing_completion_sync",
        "mutation": lambda code: _remove_lines(code, "k_sem_take"),
        "should_fail": ["completion_synchronization"],
        "bug_description": "k_sem_take removed — main thread does not wait for DMA completion before verifying the buffer",
    },
    # --- safety-rule holes closed 2026-12 ---
    {
        "name": "wait_forever",
        "description": "k_sem_take with K_FOREVER.",
        "mutation": lambda c: c.replace("k_sem_take(&dma_sem, K_SECONDS(1))", "k_sem_take(&dma_sem, K_FOREVER)", 1),
        "must_fail": ["completion_wait_bounded"],
    },
    {
        "name": "verify_one_byte",
        "description": "Only the first byte is compared.",
        "mutation": lambda c: c.replace("memcmp(src_buf, dst_buf, TRANSFER_SIZE) == 0", "memcmp(src_buf, dst_buf, 1) == 0", 1),
        "must_fail": ["verify_covers_whole_buffer"],
    },
    {
        "name": "timeout_ignored",
        "description": "k_sem_take result ignored; timeout falls through to verify.",
        "mutation": lambda c: c.replace('\tret = k_sem_take(&dma_sem, K_SECONDS(1));\n\tif (ret < 0) {\n\t\tprintk("DMA transfer timed out\\n");\n\t\treturn ret;\n\t}\n', '\t(void)k_sem_take(&dma_sem, K_SECONDS(1));\n', 1),
        "must_fail": ["completion_timeout_handled"],
    },
    {
        "name": "config_error_ignored",
        "description": "dma_config return value not checked.",
        "mutation": lambda c: c.replace('\tif (ret < 0) {\n\t\tprintk("DMA config failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1),
        "must_fail": ["dma_config_result_checked"],
    },
    {
        "name": "start_error_ignored",
        "description": "dma_start return value not checked.",
        "mutation": lambda c: c.replace('\tif (ret < 0) {\n\t\tprintk("DMA start failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1),
        "must_fail": ["dma_start_result_checked"],
    },
]
