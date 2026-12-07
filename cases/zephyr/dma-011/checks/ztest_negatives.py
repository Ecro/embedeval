"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "only_first_block",
        "description": "block_count left at 1: only the head descriptor runs",
        "mutation": lambda code: code.replace(
            ".block_count       = 3,", ".block_count       = 1,"
        ),
    },
    {
        "name": "chain_skips_middle",
        "description": "the head block links straight to the last one",
        "mutation": lambda code: code.replace(
            ".next_block     = &blk_b,", ".next_block     = &blk_c,"
        ).replace(".block_count       = 3,", ".block_count       = 2,"),
    },
    {
        "name": "pairs_crossed",
        "description": "src_b is sent to dst_c and src_c to dst_b",
        "mutation": lambda code: code.replace(
            ".dest_address   = (uintptr_t)dst_c,", ".dest_address   = (uintptr_t)dst_b_tmp,"
        ).replace(
            ".dest_address   = (uintptr_t)dst_b,", ".dest_address   = (uintptr_t)dst_c,"
        ).replace("dst_b_tmp", "dst_b"),
    },
    {
        "name": "no_wait",
        "description": "returns before the completion callback",
        "mutation": lambda code: code.replace(
            "\twhile (!done) {\n\t\tk_msleep(1);\n\t}\n", ""
        ),
    },
]
