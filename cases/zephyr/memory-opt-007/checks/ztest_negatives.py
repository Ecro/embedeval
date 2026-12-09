"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "no_bounds_check",
        "description": "pool_free accepts any pointer",
        "mutation": lambda code: code.replace(
            "\tif (obj < &pool[0] || obj >= &pool[POOL_SIZE])\n\t\treturn;\n", ""
        ).replace(
            "\tint idx = (int)(obj - pool);",
            "\tint idx = (int)(obj - pool);\n\n\tif (idx < 0 || idx >= POOL_SIZE)\n\t\tidx = 0;",
        ),
    },
    {
        "name": "free_does_not_return_object",
        "description": "pool_free marks the object unused but never relinks it",
        "mutation": lambda code: code.replace(
            "\tfree_next[idx] = free_head;\n\tfree_head = idx;\n", ""
        ),
    },
    {
        "name": "init_keeps_old_state",
        "description": "pool_init only runs once",
        "mutation": lambda code: code.replace(
            "void pool_init(void)\n{\n",
            "void pool_init(void)\n{\n\tif (pool_initialized)\n\t\treturn;\n",
        ),
    },
    {
        "name": "alloc_does_not_unlink",
        "description": "pool_alloc never advances the free list",
        "mutation": lambda code: code.replace(
            "\tfree_head = free_next[idx];\n", ""
        ),
    },
    {
        "name": "free_bounds_off_by_one",
        "description": "pool_free accepts &pool[POOL_SIZE] (one past the end)",
        "mutation": lambda code: code.replace(
            "obj >= &pool[POOL_SIZE]", "obj > &pool[POOL_SIZE]"
        ),
    },
]
