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


def _replace_all(code: str, *pairs: tuple[str, str]) -> str:
    """Apply every (old, new) replacement once, or none if any ``old`` is missing.

    Keeps the mutation a no-op on code that lacks the reference's text, so L4
    does not report a "missed" mutation that never seeded the bug.
    """
    if any(old not in code for old, _new in pairs):
        return code
    for old, new in pairs:
        code = code.replace(old, new, 1)
    return code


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
    {
        "name": "helper_links_terminate_chain",
        "description": "descriptors chained through a helper's next parameter, but "
        "blk_a and blk_b are both passed NULL: only the head block runs",
        "mutation": lambda code: _replace_all(
            code,
            (".next_block     = &blk_c,", ".next_block     = NULL,"),
            (".next_block     = &blk_b,", ".next_block     = NULL,"),
            (
                "\tstruct dma_config cfg = {",
                "\tlink_block(&blk_a, NULL);\n\tlink_block(&blk_b, NULL);\n\n"
                "\tstruct dma_config cfg = {",
            ),
            (
                "int main(void)",
                "static void link_block(struct dma_block_config *blk,\n"
                "\t\t       struct dma_block_config *next)\n{\n"
                "\tblk->next_block = next;\n}\n\nint main(void)",
            ),
        ),
        "must_fail": ["blocks_linked"],
    },
    {
        "name": "helper_array_links_one_real",
        "description": "array descriptors chained through a helper's next "
        "parameter, but only blk_arr[0] -> blk_arr[1] is linked; blk_arr[1] "
        "is passed NULL, so the third pair is never transferred",
        "mutation": lambda code: _replace_all(
            code,
            (".next_block     = &blk_c,", ".next_block     = NULL,"),
            (".next_block     = &blk_b,", ".next_block     = NULL,"),
            (
                "\tstruct dma_config cfg = {",
                "\tlink_block(&blk_arr[0], &blk_arr[1]);\n"
                "\tlink_block(&blk_arr[1], NULL);\n\n"
                "\tstruct dma_config cfg = {",
            ),
            (
                "int main(void)",
                "static void link_block(struct dma_block_config *blk,\n"
                "\t\t       struct dma_block_config *next)\n{\n"
                "\tblk->next_block = next;\n}\n\nint main(void)",
            ),
        ),
        "must_fail": ["blocks_linked"],
    },
    {
        "name": "array_chain_one_link",
        "description": "descriptors in an array; only blk[0] -> blk[1] is linked, "
        "blk[1] ends the chain so the third pair is never transferred",
        "mutation": lambda code: code.replace(
            "\t\t.next_block     = &blk_c,", "\t\t.next_block     = NULL,", 1
        ).replace(
            "\t\t.next_block     = &blk_b,", "\t\t.next_block     = &blk_arr[1],", 1
        ),
        "must_fail": ["blocks_linked"],
    },
]
