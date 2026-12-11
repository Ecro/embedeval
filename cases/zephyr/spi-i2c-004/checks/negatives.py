"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

_WREN_BLOCK = (
    "\t/* Write enable */\n\tret = flash_write_enable(spi_dev);\n\tif (ret < 0) {\n"
    '\t\tprintk("Write enable failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n'
)
_WAIT_BLOCK = (
    "\t/* Wait for write to complete */\n\tret = flash_wait_ready(spi_dev);\n\tif (ret < 0) {\n"
    '\t\tprintk("Flash busy-wait failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n'
)

NEGATIVES = [
    {
        "name": "no_write_enable",
        "description": "the Write Enable command is never sent (helper left uncalled), so the program is ignored by the flash",
        "mutation": lambda code: code.replace(_WREN_BLOCK, ""),
        "must_fail": ["write_enable_sent_before_program"],
    },
    {
        "name": "write_enable_after_program",
        "description": "Write Enable is sent after the Page Program command instead of before it",
        "mutation": lambda code: code.replace(_WREN_BLOCK, "").replace(
            _WAIT_BLOCK, _WREN_BLOCK + "\n" + _WAIT_BLOCK
        ),
        "must_fail": ["write_enable_sent_before_program"],
    },
    {
        "name": "readback_without_wait",
        "description": "the status register is never polled; the read-back races the write",
        "mutation": lambda code: code.replace(_WAIT_BLOCK, ""),
        "must_fail": ["status_polled_before_readback"],
    },
    {
        "name": "wip_polarity_inverted",
        "description": "the poll reports ready while WIP is still set",
        "mutation": lambda code: code.replace(
            "if ((rx_data[1] & FLASH_WIP_BIT) == 0) {",
            "if ((rx_data[1] & FLASH_WIP_BIT) != 0) {",
        ),
        "must_fail": ["wip_poll_waits_while_busy"],
    },
    {
        "name": "program_error_falls_through",
        "description": "a failed spi_write() of the program command is printed, then the sequence carries on",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Flash write failed: %d\\n", ret);\n\t\treturn ret;\n',
            '\t\tprintk("Flash write failed: %d\\n", ret);\n',
        ),
        "must_fail": ["spi_errors_abort_sequence"],
    },
    {
        "name": "wip_reads_cmd_byte",
        "description": "WIP tested on rx_data[0], the byte clocked in during the 0x05 command",
        "mutation": lambda code: code.replace("rx_data[1] & FLASH_WIP_BIT", "rx_data[0] & FLASH_WIP_BIT", 1),
        "must_fail": ["wip_bit_read_from_status_byte"],
    },
    {
        "name": "verify_compare_wrong",
        "description": "read-back byte compared with 0xFF (the erased value) instead of 0xAB",
        "mutation": lambda code: code.replace("if (read_data == FLASH_DATA_BYTE) {", "if (read_data == 0xFF) {", 1),
        "must_fail": ["verify_compares_with_0xab"],
    },
]

NEGATIVES += [
    {
        "name": "wip_polarity_inverted_unsigned_zero",
        "description": "the poll keeps waiting once WIP reads `== 0U` (clear) "
        "and stops while busy",
        "mutation": lambda code: code.replace(
            "\t\tif ((rx_data[1] & FLASH_WIP_BIT) == 0) {\n\t\t\treturn 0;\n\t\t}\n"
            "\t\tk_sleep(K_MSEC(1));\n",
            "\t\tif ((rx_data[1] & FLASH_WIP_BIT) == 0U) {\n\t\t\tk_sleep(K_MSEC(1));\n"
            "\t\t\tcontinue;\n\t\t}\n\t\treturn 0;\n",
            1,
        ),
        "must_fail": ["wip_poll_waits_while_busy"],
    },
]
