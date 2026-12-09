"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c).

The hidden Ztest suite's seeded bugs are in ztest_negatives.py.
"""

NEGATIVES = [
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "post_invalidate_fixed_len",
        "description": (
            "post-DMA invalidate covers only TRANSFER_SIZE (64) bytes whatever len "
            "is; a longer copy reads stale cache lines past byte 64"
        ),
        "mutation": lambda code: code.replace(
            "\tsys_cache_data_invd_range(dst, len);\n\treturn 0;\n",
            "\tsys_cache_data_invd_range(dst, TRANSFER_SIZE);\n\treturn 0;\n",
            1,
        ),
        "must_fail": ["cache_ops_cover_transfer_len"],
    },
    {
        "name": "pre_flush_sizeof_demo_buffer",
        "description": "source flush sized by the demo buffer, not len",
        "mutation": lambda code: code.replace(
            "sys_cache_data_flush_range((void *)src, len);",
            "sys_cache_data_flush_range((void *)src, sizeof(src_buf));",
            1,
        ),
        "must_fail": ["cache_ops_cover_transfer_len"],
    },
]
