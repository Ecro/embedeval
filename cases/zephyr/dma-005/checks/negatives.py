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
    # --- call-flow ordering (2026-12-11): flush of dst accepted pre-DMA ---
    {
        "name": "no_dst_maintenance_before_start",
        "description": "dst is neither invalidated nor cleaned before dma_start()",
        "mutation": lambda code: code.replace(
            "\tsys_cache_data_invd_range(dst, len);\n\n", "\n", 1
        ),
        "must_fail": ["pre_invalidate_dst_before_dma"],
    },
    {
        "name": "pre_maintenance_on_src_only",
        "description": "the pre-DMA invalidate targets src; dst keeps dirty lines",
        "mutation": lambda code: code.replace(
            "\tsys_cache_data_invd_range(dst, len);\n\n",
            "\tsys_cache_data_invd_range((void *)src, len);\n\n",
            1,
        ),
        "must_fail": ["pre_invalidate_dst_before_dma"],
    },
    {
        "name": "post_invalidate_moved_before_wait",
        "description": "the post-DMA invalidate runs before k_sem_take(), mid-transfer",
        "mutation": lambda code: code.replace(
            "\tsys_cache_data_invd_range(dst, len);\n\treturn 0;\n",
            "\treturn 0;\n",
            1,
        ).replace(
            "\tret = k_sem_take(",
            "\tsys_cache_data_invd_range(dst, len);\n\tret = k_sem_take(",
            1,
        ),
        "must_fail": ["post_invalidate_dst_after_dma"],
    },
    {
        "name": "start_before_config",
        "description": "dma_start() is called before dma_config()",
        "mutation": lambda code: code.replace(
            "\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);",
            "\tdma_start(dma_dev, DMA_CHANNEL);\n"
            "\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);",
            1,
        ),
        "must_fail": ["config_before_start"],
    },
]
