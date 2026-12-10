"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and make the hidden tests fail;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "mask_filter_only_no_range_check",
        "description": (
            "relies on the 0x7F0 mask filter alone, so 0x12C..0x12F (which the "
            "mask cannot exclude) are accepted"
        ),
        "mutation": lambda code: code.replace(
            "\tif (frame->id < ID_FIRST || frame->id > ID_LAST) {\n\t\treturn;\n\t}\n",
            "",
        ).replace(
            "#define NUM_IDS  (ID_LAST - ID_FIRST + 1U)",
            "#define NUM_IDS  16U",
        ),
    },
    {
        "name": "remote_frames_counted",
        "description": "RTR frames on a wanted ID are queued and counted like data frames",
        "mutation": lambda code: code.replace(
            "\tif ((frame->flags & CAN_FRAME_RTR) != 0U) {\n\t\treturn;\n\t}\n", ""
        ),
    },
    {
        "name": "extended_ids_counted",
        "description": (
            "a second filter for 29-bit IDs is installed and the callback never "
            "checks the IDE flag, so extended 0x120..0x12B are counted"
        ),
        "mutation": lambda code: code.replace(
            "\tif ((frame->flags & CAN_FRAME_IDE) != 0U) {\n\t\treturn;\n\t}\n", ""
        ).replace(
            "\tret = can_add_rx_filter(can_dev, rx_callback, NULL, &filter);\n",
            "\tret = can_add_rx_filter(can_dev, rx_callback, NULL, &filter);\n"
            "\tconst struct can_filter ext_filter = {\n"
            "\t\t.id = FILTER_ID, .mask = 0x1FFFFFF0U, .flags = CAN_FILTER_IDE,\n"
            "\t};\n"
            "\t(void)can_add_rx_filter(can_dev, rx_callback, NULL, &ext_filter);\n",
        ),
    },
    {
        "name": "queue_too_shallow",
        "description": (
            "message queue of 8 frames: a 16-frame burst overflows before the "
            "lower-priority processing thread runs"
        ),
        "mutation": lambda code: code.replace(
            "#define RX_QUEUE_DEPTH 16", "#define RX_QUEUE_DEPTH 8"
        ),
    },
    {
        "name": "length_always_8",
        "description": "last payload reports 8 bytes regardless of the frame's DLC",
        "mutation": lambda code: code.replace(
            "\t\ts->len = len;\n", "\t\ts->len = CAN_MAX_DLEN;\n"
        ),
    },
    {
        "name": "queues_frame_pointer",
        "description": (
            "the callback queues the frame pointer instead of a copy; the frame "
            "is only valid during the callback"
        ),
        "mutation": lambda code: code.replace(
            "K_MSGQ_DEFINE(rx_msgq, sizeof(struct can_frame), RX_QUEUE_DEPTH, 4);",
            "K_MSGQ_DEFINE(rx_msgq, sizeof(struct can_frame *), RX_QUEUE_DEPTH, 4);",
        ).replace(
            "\t(void)k_msgq_put(&rx_msgq, frame, K_NO_WAIT);",
            "\t(void)k_msgq_put(&rx_msgq, &frame, K_NO_WAIT);",
        ).replace(
            "\tstruct can_frame frame;\n\n\tARG_UNUSED(p1);",
            "\tstruct can_frame *fp;\n\tstruct can_frame frame;\n\n\tARG_UNUSED(p1);",
        ).replace(
            "\t\tif (k_msgq_get(&rx_msgq, &frame, K_FOREVER) != 0) {\n\t\t\tcontinue;\n\t\t}\n",
            "\t\tif (k_msgq_get(&rx_msgq, &fp, K_FOREVER) != 0) {\n\t\t\tcontinue;\n\t\t}\n"
            "\t\tframe = *fp;\n",
        ),
    },
]
