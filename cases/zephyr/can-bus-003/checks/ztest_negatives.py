"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and make the hidden tests fail;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "stmin_reserved_as_zero",
        "description": "reserved STmin values treated as 0 instead of 127 ms",
        "mutation": lambda code: code.replace(
            "\treturn 127000U;\n", "\treturn 0U;\n"
        ),
    },
    {
        "name": "stmin_always_milliseconds",
        "description": "every STmin byte read as milliseconds (0xF3 -> 243 ms)",
        "mutation": lambda code: code.replace(
            "\tif (stmin <= 0x7FU) {\n\t\treturn (uint32_t)stmin * 1000U;\n\t}\n",
            "\treturn (uint32_t)stmin * 1000U;\n",
        ),
    },
    {
        "name": "sequence_number_starts_at_zero",
        "description": "first Consecutive Frame carries SN 0 instead of 1",
        "mutation": lambda code: code.replace(
            "\tuint8_t sn = 1U;\n", "\tuint8_t sn = 0U;\n"
        ),
    },
    {
        "name": "sequence_number_not_wrapped",
        "description": "SN is not taken modulo 16, so SN 16 spills into the PCI nibble",
        "mutation": lambda code: code.replace(
            "\t\tsn = (sn + 1U) & 0x0FU;\n", "\t\tsn = (uint8_t)(sn + 1U);\n"
        ),
    },
    {
        "name": "block_size_ignored",
        "description": "sends every CF after the first FC, ignoring BS",
        "mutation": lambda code: code.replace(
            "bool block_end = !last && block_size != 0U && (in_block + 1U == block_size);",
            "bool block_end = false;",
        ),
    },
    {
        "name": "wait_does_not_restart_n_bs",
        "description": "N_Bs is a single deadline from the FF; FC.WAIT does not restart it",
        "mutation": lambda code: code.replace(
            "\tint waits = 0;\n\n\tfor (;;) {\n"
            "\t\tif (k_msgq_get(&fc_msgq, fc, K_MSEC(N_BS_MS)) != 0) {",
            "\tint waits = 0;\n\tk_timepoint_t end = sys_timepoint_calc(K_MSEC(N_BS_MS));\n\n"
            "\tfor (;;) {\n"
            "\t\tif (k_msgq_get(&fc_msgq, fc, sys_timepoint_timeout(end)) != 0) {",
        ),
    },
    {
        "name": "no_wait_limit",
        "description": "any number of FC.WAIT accepted (no abort on the 4th)",
        "mutation": lambda code: code.replace(
            "\t\t\tif (++waits > MAX_WAIT_FCS) {\n\t\t\t\treturn -EBUSY;\n\t\t\t}\n", ""
        ).replace("\tint waits = 0;\n", ""),
    },
    {
        "name": "invalid_flow_status_as_cts",
        "description": "reserved flow status values are treated as ContinueToSend",
        "mutation": lambda code: code.replace(
            "\t\tdefault:\n\t\t\treturn -EPROTO;\n", "\t\tdefault:\n\t\t\treturn 0;\n"
        ),
    },
    {
        "name": "fc_queue_never_flushed",
        "description": (
            "every FC is queued whenever it arrives and the queue is not flushed "
            "before waiting, so a stale or duplicate FC is consumed later"
        ),
        "mutation": lambda code: code.replace(
            "\tif (!atomic_get(&awaiting_fc)) {\n\t\treturn; /* unexpected FC: ignored */\n\t}\n",
            "",
        ).replace(
            "static void arm_fc(void)\n{\n\tk_msgq_purge(&fc_msgq);\n",
            "static void arm_fc(void)\n{\n",
        ).replace(
            "\tatomic_set(&awaiting_fc, 0);\n\tk_msgq_purge(&fc_msgq);\n",
            "\tatomic_set(&awaiting_fc, 0);\n",
        ),
    },
    {
        "name": "non_fc_frames_parsed_as_fc",
        "description": "PCI type of frames on 0x7E8 not checked; an SF is read as a Flow Control",
        "mutation": lambda code: code.replace(
            "\tif (can_dlc_to_bytes(frame->dlc) < 3U || (frame->data[0] >> 4) != PCI_FC) {",
            "\tif (can_dlc_to_bytes(frame->dlc) < 3U) {",
        ),
    },
    {
        "name": "zero_padding",
        "description": "unused bytes padded with 0x00 instead of 0xCC",
        "mutation": lambda code: code.replace(
            "#define ISOTP_PAD   0xCCU", "#define ISOTP_PAD   0x00U"
        ),
    },
]
