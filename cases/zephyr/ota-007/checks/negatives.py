"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "uint16_bytes_received",
        "description": 'uint16_t counter (wraps at 65536 -> 0%)',
        "mutation": lambda code: code.replace('size_t bytes_received = 0;', 'uint16_t bytes_received = 0;', 1),
        "must_fail": ["received_counter_not_narrow"],
    },
    {
        "name": "no_done_true",
        "description": 'done(true) omitted',
        "mutation": lambda code: code.replace('\tret = dfu_target_done(true);\n\tif (ret < 0) {\n\t\tprintk("dfu_target_done failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1),
        "must_fail": ["done_true_after_download"],
    },
    {
        "name": "init_size_zero",
        "description": 'init with size 0',
        "mutation": lambda code: code.replace('dfu_target_init(DFU_TARGET_IMAGE_TYPE_MCUBOOT, 0, TOTAL_IMAGE_SIZE, NULL);', 'dfu_target_init(DFU_TARGET_IMAGE_TYPE_MCUBOOT, 0, 0, NULL);', 1),
        "must_fail": ["init_size_nonzero"],
    },
]
