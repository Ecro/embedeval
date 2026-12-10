"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "coils_packed_msb_first",
        "description": "Read Coils packs the first coil into the MSB of each byte",
        "mutation": lambda code: code.replace(
            "pdu_out[2 + i / 8] |= (uint8_t)(1U << (i % 8));",
            "pdu_out[2 + i / 8] |= (uint8_t)(0x80U >> (i % 8));",
        ),
    },
    {
        "name": "read_register_limit_127",
        "description": "FC 03/04 quantity limit taken as 127 instead of 125",
        "mutation": lambda code: code.replace(
            "#define MAX_READ_REGS    125", "#define MAX_READ_REGS    127"
        ),
    },
    {
        "name": "address_range_wraps_16bit",
        "description": "start + quantity computed in 16 bits, so 0xFFFF + 2 wraps to 1",
        "mutation": lambda code: code.replace(
            "return (uint32_t)start + (uint32_t)qty <= size;",
            "return (uint16_t)(start + qty) <= size;",
        ),
    },
    {
        "name": "address_checked_before_quantity",
        "description": "FC 03/04 report exception 02 before checking the quantity (03)",
        "mutation": lambda code: code.replace(
            "\t\tif (q < 1 || q > MAX_READ_REGS) {\n\t\t\treturn -EX_ILLEGAL_DATA_VALUE;\n\t\t}\n"
            "\t\tif (!range_ok(a, q, n)) {\n\t\t\treturn -EX_ILLEGAL_DATA_ADDR;\n\t\t}\n",
            "\t\tif (!range_ok(a, q, n)) {\n\t\t\treturn -EX_ILLEGAL_DATA_ADDR;\n\t\t}\n"
            "\t\tif (q < 1 || q > MAX_READ_REGS) {\n\t\t\treturn -EX_ILLEGAL_DATA_VALUE;\n\t\t}\n",
        ),
    },
    {
        "name": "broadcast_answered",
        "description": "broadcast requests are processed and answered like unicast ones",
        "mutation": lambda code: code.replace(
            "\tif (addr == MB_BROADCAST_ADDR) {\n\t\tuint8_t fc = req[1];",
            "\tif (0) {\n\t\tuint8_t fc = req[1];",
        ),
    },
    {
        "name": "broadcast_writes_ignored",
        "description": "broadcast frames are dropped without executing the write",
        "mutation": lambda code: code.replace(
            "(void)process_pdu(&req[1], req_len - 3, scratch);", "(void)scratch;"
        ),
    },
    {
        "name": "fc16_byte_count_unchecked",
        "description": "Write Multiple Registers does not compare byte count with 2 x quantity",
        "mutation": lambda code: code.replace(
            "if (q < 1 || q > MAX_WRITE_REGS || bc != q * 2) {",
            "if (q < 1 || q > MAX_WRITE_REGS) {",
        ),
    },
    {
        "name": "fc05_any_value_accepted",
        "description": "Write Single Coil accepts any value (non-zero = ON)",
        "mutation": lambda code: code.replace(
            "\t\tif (v != 0x0000 && v != 0xFF00) {\n\t\t\treturn -EX_ILLEGAL_DATA_VALUE;\n\t\t}\n",
            "",
        ).replace("coils[a] = (v == 0xFF00);", "coils[a] = (v != 0);"),
    },
    {
        "name": "exception_without_error_bit",
        "description": "exception response repeats the function code without setting bit 7",
        "mutation": lambda code: code.replace(
            "rsp[1] = (uint8_t)(req[1] | 0x80);", "rsp[1] = req[1];"
        ),
    },
    {
        "name": "response_crc_high_byte_first",
        "description": "response CRC appended high byte first",
        "mutation": lambda code: code.replace(
            "\trsp[len] = (uint8_t)(crc & 0xFF);\n\trsp[len + 1] = (uint8_t)(crc >> 8);",
            "\trsp[len] = (uint8_t)(crc >> 8);\n\trsp[len + 1] = (uint8_t)(crc & 0xFF);",
        ),
    },
    {
        "name": "fc16_partial_write",
        "description": "Write Multiple Registers writes the registers that exist before failing with 02",
        "mutation": lambda code: code.replace(
            "\t\tif (!range_ok(a, q, NUM_HOLDING)) {\n\t\t\treturn -EX_ILLEGAL_DATA_ADDR;\n\t\t}\n"
            "\t\tfor (uint16_t i = 0; i < q; i++) {\n",
            "\t\tfor (uint16_t i = 0; i < q && (uint32_t)a + i < NUM_HOLDING; i++) {\n"
            "\t\t\tholding_regs[a + i] = get_be16(&pdu[6 + 2 * i]);\n\t\t}\n"
            "\t\tif (!range_ok(a, q, NUM_HOLDING)) {\n\t\t\treturn -EX_ILLEGAL_DATA_ADDR;\n\t\t}\n"
            "\t\tfor (uint16_t i = 0; i < q; i++) {\n",
        ),
    },
    {
        "name": "pdu_length_not_checked",
        "description": "FC 03/04 ignore extra or missing request bytes",
        "mutation": lambda code: code.replace(
            "\t\tuint32_t n = (fc == FC_READ_HOLDING) ? NUM_HOLDING : NUM_INPUT;\n\n"
            "\t\tif (pdu_len != 5) {",
            "\t\tuint32_t n = (fc == FC_READ_HOLDING) ? NUM_HOLDING : NUM_INPUT;\n\n"
            "\t\tif (pdu_len < 5) {",
        ),
    },
]
