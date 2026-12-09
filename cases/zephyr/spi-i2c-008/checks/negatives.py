"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    {
        "name": "register_error_falls_through",
        "description": "a failed i2c_target_register() is printed, then 'I2C target registered' is printed anyway",
        "mutation": lambda code: code.replace(
            '\t\tprintk("I2C target register failed: %d\\n", ret);\n\t\treturn ret;\n',
            '\t\tprintk("I2C target register failed: %d\\n", ret);\n',
        ),
        "must_fail": ["register_error_aborts"],
    },
]
