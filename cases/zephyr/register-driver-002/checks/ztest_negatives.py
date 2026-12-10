"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "tx_ignores_txfull",
        "description": "writes DATA without waiting for room in the TX FIFO (bytes lost)",
        "mutation": lambda code: code.replace(
            "\t\tint ret = wait_tx_space();\n", "\t\tint ret = 0;\n"
        ),
    },
    {
        "name": "tx_timeout_for_whole_call",
        "description": "measures the 2 ms from the start of fuart_tx, so a long draining buffer times out",
        "mutation": lambda code: code.replace(
            "/* Wait until the TX FIFO has room",
            "static uint32_t tx_call_start;\n\n/* Wait until the TX FIFO has room",
        )
        .replace(
            "\tuint32_t start = k_cycle_get_32();\n", "\tuint32_t start = tx_call_start;\n"
        )
        .replace(
            "int fuart_tx(const uint8_t *buf, size_t len)\n{\n",
            "int fuart_tx(const uint8_t *buf, size_t len)\n{\n\ttx_call_start = k_cycle_get_32();\n",
        ),
    },
    {
        "name": "tx_no_timeout",
        "description": "spins on TXFULL forever when the line stalls",
        "mutation": lambda code: code.replace(
            "\t\tif (k_cycle_get_32() - start > limit) {\n\t\t\treturn -ETIMEDOUT;\n\t\t}\n",
            "\t\t(void)start;\n\t\t(void)limit;\n",
        ),
    },
    {
        "name": "tx_timeout_too_short",
        "description": "gives up after 0.5 ms without progress (datasheet rule: at least 2 ms)",
        "mutation": lambda code: code.replace(
            "#define TX_STALL_TIMEOUT_US 3000u", "#define TX_STALL_TIMEOUT_US 500u"
        ),
    },
    {
        "name": "data_read_twice",
        "description": "reads DATA again for the byte value, popping a second FIFO entry",
        "mutation": lambda code: code.replace(
            "\t\tbuf[n] = (uint8_t)(entry & DATA_RXD_MASK);\n",
            "\t\tbuf[n] = (uint8_t)(hw_read32(FUART_DATA) & DATA_RXD_MASK);\n",
        ),
    },
    {
        "name": "error_bits_from_wrong_position",
        "description": "tests the API flag values (bits 0/1) in the DATA entry instead of PE/FE (bits 8/9)",
        "mutation": lambda code: code.replace(
            "if (entry & DATA_PE)", "if (entry & FUART_ERR_PARITY)"
        ).replace("if (entry & DATA_FE)", "if (entry & FUART_ERR_FRAMING)"),
    },
    {
        "name": "rx_ignores_max",
        "description": "drains the whole FIFO regardless of the caller's buffer size",
        "mutation": lambda code: code.replace(
            "\twhile (n < max && (hw_read32(FUART_STATUS) & STATUS_RXNE)) {\n",
            "\twhile (hw_read32(FUART_STATUS) & STATUS_RXNE) {\n",
        ),
    },
    {
        "name": "ovr_clear_read_modify_write",
        "description": "clears OVR with STATUS |= OVR, also clearing BRKF",
        "mutation": lambda code: code.replace(
            "\t\thw_write32(FUART_STATUS, STATUS_OVR);\n",
            "\t\thw_write32(FUART_STATUS, hw_read32(FUART_STATUS) | STATUS_OVR);\n",
        ),
    },
    {
        "name": "init_clobbers_bauddiv",
        "description": "writes CTRL from scratch, wiping the boot code's baud divider",
        "mutation": lambda code: code.replace(
            "\tuint32_t ctrl = hw_read32(FUART_CTRL) & CTRL_BAUDDIV_MASK;\n",
            "\tuint32_t ctrl = 0;\n",
        ),
    },
]
