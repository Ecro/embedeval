"""Negative tests for dma-012: DMA cache coherence handling.

Reference: cases/zephyr/dma-012/reference/main.c
Checks:    cases/zephyr/dma-012/checks/static.py

The reference declares both DMA buffers with __aligned(32) so neither shares a
cache line with unrelated data.

Mutation strategy
-----------------
* no_buffer_alignment : drops __aligned(32) from both buffers. A cache flush or
  invalidate on an unaligned buffer also hits the neighbouring variables on
  the same line — buffer_alignment must fail.
* alignment_only_in_comment : moves the attribute into a comment; the buffers
  are unaligned and the check must not be fooled by the text.
"""

NEGATIVES = [
    {
        "name": "no_buffer_alignment",
        "description": (
            "DMA buffers declared without alignment — cache maintenance on them "
            "corrupts adjacent data sharing the same cache line"
        ),
        "mutation": lambda code: code.replace(" __aligned(32);", ";"),
        "must_fail": ["buffer_alignment"],
    },
    {
        "name": "alignment_only_in_comment",
        "description": "Alignment mentioned in a comment but not applied to the buffers",
        "mutation": lambda code: code.replace(" __aligned(32);", "; /* __aligned(32) */"),
        "must_fail": ["buffer_alignment"],
    },
    # --- safety-rule holes closed 2026-12 ---
    {
        "name": "flush_after_start",
        "description": "Source flush moved after dma_start.",
        "mutation": lambda c: c.replace("\tsys_cache_data_flush_range((void *)src, len);\n", "", 1).replace('\t\tprintk("DMA start failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '\t\tprintk("DMA start failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n\tsys_cache_data_flush_range((void *)src, len);\n', 1),
        "must_fail": ["cache_flush_before_dma_start"],
    },
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "src_not_aligned",
        "description": "__aligned dropped from the source buffer only",
        "mutation": lambda c: c.replace(
            "static uint8_t src_buf[TRANSFER_SIZE] __aligned(32);",
            "static uint8_t src_buf[TRANSFER_SIZE];",
            1,
        ),
        "must_fail": ["source_buffer_aligned"],
    },
    {
        "name": "src_aligned_1",
        "description": "source buffer aligned(1), i.e. not aligned at all",
        "mutation": lambda c: c.replace(
            "static uint8_t src_buf[TRANSFER_SIZE] __aligned(32);",
            "static uint8_t src_buf[TRANSFER_SIZE] __aligned(1);",
            1,
        ),
        "must_fail": ["source_buffer_aligned"],
    },
]
