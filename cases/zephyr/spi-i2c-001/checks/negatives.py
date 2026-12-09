"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    {
        "name": "read_error_returns_zero",
        "description": "a failed WHO_AM_I read is printed but main() returns 0 (success)",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Failed to read WHO_AM_I: %d\\n", ret);\n\t\treturn ret;',
            '\t\tprintk("Failed to read WHO_AM_I: %d\\n", ret);\n\t\treturn 0;',
        ),
        "must_fail": ["read_error_returned"],
    },
]
