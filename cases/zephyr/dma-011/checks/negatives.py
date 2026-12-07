"""Negative tests for dma-011: scatter-gather linked block descriptors.

Reference: cases/zephyr/dma-011/reference/main.c
Checks:    cases/zephyr/dma-011/checks/static.py

The checks accept an array of descriptors chained in a loop and a
#define-d block count as well as the reference's three named structs.
These mutations confirm the relaxed checks still reject broken chains.

Mutation strategy
-----------------
* chain_broken          : blk_b no longer links to blk_c, leaving one
                          explicit link; blocks_linked must fail.
* block_count_one       : block_count = 1 transfers only the head block.
* block_count_macro_two : block_count via a #define that resolves to 2.
* two_descriptors_only  : blk_c removed (renamed into a comment), so only
                          two descriptors exist.
"""

NEGATIVES = [
    {
        "name": "chain_broken",
        "description": "Middle descriptor does not link to the last one",
        "mutation": lambda code: code.replace(
            ".next_block     = &blk_c,", ".next_block     = NULL,"
        ),
        "must_fail": ["blocks_linked"],
    },
    {
        "name": "block_count_one",
        "description": "dma_config declares a single block",
        "mutation": lambda code: code.replace(
            ".block_count       = 3,", ".block_count       = 1,"
        ),
        "must_fail": ["block_count_three"],
    },
    {
        "name": "block_count_macro_two",
        "description": "block_count is a macro that resolves to 2",
        "mutation": lambda code: code.replace(
            "#define BLK 64", "#define BLK 64\n#define NBLK 2"
        ).replace(".block_count       = 3,", ".block_count       = NBLK,"),
        "must_fail": ["block_count_three"],
    },
    {
        "name": "two_descriptors_only",
        "description": "Only two dma_block_config structs are declared",
        "mutation": lambda code: code.replace(
            "static struct dma_block_config blk_c =",
            "static const struct /* dma_block_config */ { uintptr_t a, b; int c; void *d; } blk_c =",
        ),
        "must_fail": ["three_block_configs"],
    },
]
