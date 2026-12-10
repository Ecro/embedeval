"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "crc_preset_zero",
        "description": "CRC register preset to 0x0000 instead of 0xFFFF",
        "mutation": lambda code: code.replace(
            "uint16_t crc = 0xFFFF;", "uint16_t crc = 0x0000;"
        ),
    },
    {
        "name": "crc_unreflected_polynomial",
        "description": "right-shifting CRC loop with the unreflected polynomial 0x8005",
        "mutation": lambda code: code.replace(
            "#define MB_CRC_POLY         0xA001U", "#define MB_CRC_POLY         0x8005U"
        ),
    },
    {
        "name": "check_crc_high_byte_first",
        "description": "frame check reads the received CRC high byte first",
        "mutation": lambda code: code.replace(
            "rx_crc = (uint16_t)frame[len - 2] | ((uint16_t)frame[len - 1] << 8);",
            "rx_crc = ((uint16_t)frame[len - 2] << 8) | (uint16_t)frame[len - 1];",
        ),
    },
    {
        "name": "build_crc_high_byte_first",
        "description": "frame builder appends the CRC high byte first",
        "mutation": lambda code: code.replace(
            "\tout[pdu_len + 1] = (uint8_t)(crc & 0xFF);\n\tout[pdu_len + 2] = (uint8_t)(crc >> 8);",
            "\tout[pdu_len + 1] = (uint8_t)(crc >> 8);\n\tout[pdu_len + 2] = (uint8_t)(crc & 0xFF);",
        ),
    },
    {
        "name": "min_frame_five_bytes",
        "description": "treats the smallest RTU frame as 5 bytes (rejects a function-code-only PDU)",
        "mutation": lambda code: code.replace(
            "#define MB_RTU_MIN_FRAME    4U", "#define MB_RTU_MIN_FRAME    5U"
        ),
    },
    {
        "name": "no_max_frame_check",
        "description": "frame check has no upper bound on the frame length",
        "mutation": lambda code: code.replace(
            "if (len < MB_RTU_MIN_FRAME || len > MB_RTU_MAX_FRAME) {",
            "if (len < MB_RTU_MIN_FRAME) {",
        ),
    },
    {
        "name": "broadcast_not_accepted",
        "description": "broadcast frames are treated as addressed to another server",
        "mutation": lambda code: code.replace(
            "\tif (frame[0] == MB_BROADCAST_ADDR) {\n\t\treturn MB_FRAME_BROADCAST;\n\t}\n",
            "",
        ),
    },
    {
        "name": "address_checked_before_crc",
        "description": "address filter runs before the CRC check",
        "mutation": lambda code: code.replace(
            "\trx_crc = (uint16_t)frame[len - 2]",
            "\tif (frame[0] != MB_BROADCAST_ADDR && frame[0] != my_addr) {\n"
            "\t\treturn MB_ERR_NOT_FOR_US;\n\t}\n"
            "\trx_crc = (uint16_t)frame[len - 2]",
        ),
    },
    {
        "name": "reserved_addresses_accepted",
        "description": "builder accepts the reserved addresses 248..255",
        "mutation": lambda code: code.replace(
            "#define MB_MAX_SERVER_ADDR  247U", "#define MB_MAX_SERVER_ADDR  255U"
        ),
    },
    {
        "name": "pdu_compared_to_frame_limit",
        "description": "builder limits the PDU (not the frame) to 256 bytes",
        "mutation": lambda code: code.replace(
            "total > MB_RTU_MAX_FRAME || total > out_size",
            "pdu_len > MB_RTU_MAX_FRAME || total > out_size",
        ),
    },
]
