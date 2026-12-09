"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    {
        "name": "burst_error_falls_through",
        "description": "a failed burst read is printed, then the garbage buffer is parsed and printed",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Burst read failed: %d\\n", ret);\n\t\treturn ret;\n',
            '\t\tprintk("Burst read failed: %d\\n", ret);\n',
        ),
        "must_fail": ["burst_read_error_aborts"],
    },
]
