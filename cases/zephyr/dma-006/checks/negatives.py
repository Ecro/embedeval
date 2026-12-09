"""Seeded bugs for dma-006 (aligned DMA buffers), checked at L0/L3."""

NEGATIVES = [
    {
        "name": "named_alignment_of_one",
        "description": "the named alignment constant is 1, so the buffers are not aligned at all",
        "mutation": lambda code: code.replace("#define ALIGN_SIZE    32", "#define ALIGN_SIZE    1"),
        "must_fail": ["alignment_value_sufficient"],
    },
    {
        "name": "src_buffer_unaligned",
        "description": "only the destination buffer is aligned",
        "mutation": lambda code: code.replace(
            "static uint8_t src_buf[TRANSFER_SIZE] __aligned(ALIGN_SIZE);",
            "static uint8_t src_buf[TRANSFER_SIZE];",
        ),
        "must_fail": ["both_buffers_aligned"],
    },
]
