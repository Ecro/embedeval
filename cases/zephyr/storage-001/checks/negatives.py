"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "write_error_ignored",
        "description": "main prints a failed nvs_store_put() but carries on and returns 0",
        "mutation": lambda code: code.replace(
            'printk("NVS write failed: %d\\n", ret);\n\t\treturn ret;',
            'printk("NVS write failed: %d\\n", ret);',
        ),
        "must_fail": ["write_failure_stops_main"],
    },
]
