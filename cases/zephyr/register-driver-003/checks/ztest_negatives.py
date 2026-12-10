"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "last_read_byte_acked",
        "description": "ACKs the final received byte before STOP (UM10204: master-receiver must NACK it)",
        "mutation": lambda code: code.replace(
            "CMD_RD | (last ? (CMD_NACK | CMD_STO) : 0)", "CMD_RD | (last ? CMD_STO : 0)"
        ),
    },
    {
        "name": "stop_instead_of_repeated_start",
        "description": "ends the write phase with STOP and starts the read with a new START",
        "mutation": lambda code: code.replace(
            "ret = write_phase(addr, wdata, wlen, false);",
            "ret = write_phase(addr, wdata, wlen, true);",
        ),
    },
    {
        "name": "al_not_checked",
        "description": "never looks at AL, so it reads RXACK after arbitration loss and keeps driving the bus",
        "mutation": lambda code: code.replace(
            "\tif (stat & STAT_AL) {\n\t\thw_write32(I2CM_STAT, STAT_AL); /* W1C: clear AL only */\n"
            "\t\treturn -EAGAIN;\n\t}\n",
            "",
        ),
    },
    {
        "name": "stop_after_arbitration_loss",
        "description": "issues a STOP after losing arbitration (the bus belongs to the other master)",
        "mutation": lambda code: code.replace(
            "\t\treturn -EAGAIN;\n\t}\n\treturn (int)stat;",
            "\t\thw_write32(I2CM_CMD, CMD_STO);\n\t\treturn -EAGAIN;\n\t}\n\treturn (int)stat;",
        ),
    },
    {
        "name": "al_not_cleared",
        "description": "returns -EAGAIN but leaves the W1C AL flag set",
        "mutation": lambda code: code.replace(
            "\t\thw_write32(I2CM_STAT, STAT_AL); /* W1C: clear AL only */\n", ""
        ),
    },
    {
        "name": "no_stop_after_nack",
        "description": "returns the NACK error without releasing the bus",
        "mutation": lambda code: code.replace(
            "\tint ret = run_cmd(CMD_STO);\n", "\tint ret = 0;\n"
        ),
    },
    {
        "name": "address_not_shifted",
        "description": "sends the 7-bit address without shifting it left for the R/W bit",
        "mutation": lambda code: code.replace(
            "send_byte((uint8_t)(addr << 1), CMD_STA", "send_byte(addr, CMD_STA"
        ),
    },
    {
        "name": "read_address_without_rw_bit",
        "description": "repeated START addresses the slave for a write, then issues RD",
        "mutation": lambda code: code.replace(
            "send_byte((uint8_t)((addr << 1) | I2C_READ_BIT), CMD_STA",
            "send_byte((uint8_t)(addr << 1), CMD_STA",
        ),
    },
    {
        "name": "busy_bus_ignored",
        "description": "starts a transaction while another master holds the bus",
        "mutation": lambda code: code.replace(
            "\treturn (hw_read32(I2CM_STAT) & STAT_BUSY) != 0;\n", "\treturn false;\n"
        ),
    },
    {
        "name": "unbounded_tip_wait",
        "description": "polls TIP forever",
        "mutation": lambda code: code.replace(
            "\t\tif (k_cycle_get_32() - start > limit) {\n\t\t\treturn -ETIMEDOUT;\n\t\t}\n",
            "\t\t(void)start;\n\t\t(void)limit;\n",
        ),
    },
    {
        "name": "tip_timeout_too_short",
        "description": "gives up on TIP after 10 us, shorter than one byte on the bus",
        "mutation": lambda code: code.replace(
            "#define TIP_TIMEOUT_US 3000u", "#define TIP_TIMEOUT_US 10u"
        ),
    },
]
