"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "bt_enable_unchecked",
        "description": "ignores bt_enable() failure",
        "mutation": lambda code: code.replace("\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n", "\tbt_enable(NULL);\n", 1),
        "must_fail": ["bt_enable_error_checked"],
    },
]
