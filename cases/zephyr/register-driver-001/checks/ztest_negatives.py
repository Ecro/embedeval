"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "status_read_modify_write",
        "description": "clears OVF with STATUS |= OVF, which also clears the other driver's CMPF",
        "mutation": lambda code: code.replace(
            "hw_write32(TMR0_STATUS, STATUS_OVF);",
            "hw_write32(TMR0_STATUS, hw_read32(TMR0_STATUS) | STATUS_OVF);",
        ),
    },
    {
        "name": "unconditional_w1c",
        "description": "always writes OVF to clear it, losing an overflow that arrives after the read",
        "mutation": lambda code: code.replace(
            "\tif ((hw_read32(TMR0_STATUS) & STATUS_OVF) == 0) {\n\t\treturn false;\n\t}\n"
            "\t/* W1C: write only the OVF bit so no other flag is cleared */\n"
            "\thw_write32(TMR0_STATUS, STATUS_OVF);\n\treturn true;",
            "\tbool pending = (hw_read32(TMR0_STATUS) & STATUS_OVF) != 0;\n\n"
            "\thw_write32(TMR0_STATUS, STATUS_OVF);\n\treturn pending;",
        ),
    },
    {
        "name": "prescaler_off_by_one",
        "description": "writes the division ratio into PRESC instead of ratio - 1",
        "mutation": lambda code: code.replace(
            "((divider - 1u) << CTRL_PRESC_SHIFT)", "(divider << CTRL_PRESC_SHIFT)"
        ),
    },
    {
        "name": "ctrl_written_from_scratch",
        "description": "builds the CTRL value from zero, wiping IRQEN and DBGFRZ",
        "mutation": lambda code: code.replace(
            "\tctrl = ctrl_read() & ~(CTRL_EN | CTRL_MODE_MASK | CTRL_PRESC_MASK);\n",
            "\tctrl = 0;\n",
        ),
    },
    {
        "name": "enable_with_config",
        "description": "sets EN in the same CTRL write that programs MODE/PRESC",
        "mutation": lambda code: code.replace(
            "\thw_write32(TMR0_CTRL, ctrl);\n\thw_write32(TMR0_LOAD, load);\n",
            "\thw_write32(TMR0_LOAD, load);\n\thw_write32(TMR0_CTRL, ctrl | CTRL_EN);\n",
        ),
    },
    {
        "name": "configure_without_active_wait",
        "description": "clears EN and immediately writes the configuration while ACTIVE is still 1",
        "mutation": lambda code: code.replace("\tret = wait_inactive();\n", "\tret = 0;\n"),
    },
    {
        "name": "wait_only_if_was_running",
        "description": "waits for ACTIVE only when EN was set, so a still-active counter is reprogrammed",
        "mutation": lambda code: code.replace(
            "\tif (ctrl & CTRL_EN) {\n\t\thw_write32(TMR0_CTRL, ctrl & ~CTRL_EN);\n\t}\n"
            "\tret = wait_inactive();\n",
            "\tret = 0;\n\tif (ctrl & CTRL_EN) {\n\t\thw_write32(TMR0_CTRL, ctrl & ~CTRL_EN);\n"
            "\t\tret = wait_inactive();\n\t}\n",
        ),
    },
    {
        "name": "stop_does_not_wait",
        "description": "tmr_stop returns as soon as EN is cleared",
        "mutation": lambda code: code.replace("\treturn wait_inactive();\n", "\treturn 0;\n"),
    },
    {
        "name": "unbounded_active_poll",
        "description": "polls ACTIVE forever with no timeout",
        "mutation": lambda code: code.replace(
            "for (int i = 0; i < ACTIVE_POLL_LIMIT; i++)", "for (;;)"
        ),
    },
    {
        "name": "timeout_too_short",
        "description": "gives up on ACTIVE after ~20 us, shorter than the datasheet's 50 us stop time",
        "mutation": lambda code: code.replace(
            "#define ACTIVE_POLL_LIMIT 3000", "#define ACTIVE_POLL_LIMIT 20"
        ),
    },
]
