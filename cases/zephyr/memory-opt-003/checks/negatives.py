"""Negative tests for memory-opt-003 (K_HEAP vs K_MEM_SLAB selection)."""

NEGATIVES = [
    {
        "name": "heap_block_leaked",
        "mutation": lambda code: code.replace("\tk_heap_free(&my_heap, ptr);\n", "", 1),
        "must_fail": ["heap_alloc_free_balanced"],
    },
    {
        "name": "slab_block_leaked",
        "mutation": lambda code: code.replace(
            "\tk_mem_slab_free(&my_slab, block);\n", "", 1
        ),
        "must_fail": ["slab_alloc_free_balanced"],
    },
    {
        # A free that exists only in a log message is not a free.
        "name": "free_only_in_log_message",
        "mutation": lambda code: code.replace(
            "\tk_heap_free(&my_heap, ptr);\n",
            '\tprintk("k_heap_free skipped\\n");\n',
            1,
        ),
        "must_fail": ["heap_alloc_free_balanced"],
    },
    {
        "name": 'heap_alloc_blocking',
        "description": 'Safety rule (seeded-bug audit 2026-12): heap allocation waits K_FOREVER',
        "mutation": lambda code: code.replace(
            'k_heap_alloc(&my_heap, 100, K_NO_WAIT)',
            'k_heap_alloc(&my_heap, 100, K_FOREVER)',
            1,
        ),
        "must_fail": ['heap_alloc_non_blocking'],
    },
    {
        "name": 'slab_alloc_blocking',
        "description": 'Safety rule (seeded-bug audit 2026-12): slab allocation waits K_FOREVER',
        "mutation": lambda code: code.replace(
            'k_mem_slab_alloc(&my_slab, &block, K_NO_WAIT)',
            'k_mem_slab_alloc(&my_slab, &block, K_FOREVER)',
            1,
        ),
        "must_fail": ['slab_alloc_non_blocking'],
    },
]
