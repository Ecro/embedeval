"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Guards the 2026-12-07 relaxations: descriptors are counted per declared object
(arrays expanded) instead of by type-name occurrences, ``block_count`` is
resolved through #define/ARRAY_SIZE, and a ternary NULL arm counts as chain
termination.
"""

import re

_SINGLE_DESCRIPTOR = re.compile(
    r"\tstruct dma_block_config block2 = \{.*?\n\t\};\n\n"
    r"\tstruct dma_block_config block1 = \{.*?\n\t\};\n\n",
    re.S,
)

NEGATIVES = [
    {
        "name": "single_descriptor",
        "description": "one dma_block_config for the whole transfer — no scatter-gather chain",
        "mutation": lambda code: _SINGLE_DESCRIPTOR.sub("", code).replace(
            "\t\t.next_block = &block1,\n", "\t\t.next_block = NULL,\n"
        ),
        "must_fail": ["multiple_block_descriptors"],
    },
    {
        "name": "block_count_one",
        "description": "three descriptors chained but block_count says 1",
        "mutation": lambda code: code.replace(
            ".block_count = NUM_BLOCKS,", ".block_count = 1,"
        ),
        "must_fail": ["block_count_matches_descriptors"],
    },
    {
        "name": "block_count_define_mismatch",
        "description": "block_count uses a #define that resolves to 2, not 3",
        "mutation": lambda code: code.replace(
            "#define NUM_BLOCKS   3\n", "#define NUM_BLOCKS   3\n#define NUM_CHAINED  2\n"
        ).replace(".block_count = NUM_BLOCKS,", ".block_count = NUM_CHAINED,"),
        "must_fail": ["block_count_matches_descriptors"],
    },
    {
        "name": "chain_never_terminated",
        "description": "last descriptor links back into the chain instead of NULL",
        "mutation": lambda code: code.replace(
            "\t\t.next_block = NULL,\n", "\t\t.next_block = &block1,\n"
        ),
        "must_fail": ["null_termination_on_last_block"],
    },
]
