"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "bt_enable_unchecked",
        "description": "ignores bt_enable() failure",
        "mutation": lambda code: code.replace("\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n", "\tbt_enable(NULL);\n", 1),
        "must_fail": ["bt_enable_error_checked"],
    },
    {
        "name": "notify_unchecked",
        "description": "ignores notify result",
        "mutation": lambda code: code.replace("\t\t\tif (err) {\n\t\t\t\tprintk(\"Notify failed: %d\\n\", err);\n\t\t\t}\n", "", 1),
        "must_fail": ["notify_return_checked"],
    },
    {
        "name": "disconnected_no_clear",
        "description": "leaves a dangling current_conn after unref",
        "mutation": lambda code: code.replace("\tbt_conn_unref(current_conn);\n\tcurrent_conn = NULL;\n", "\tbt_conn_unref(current_conn);\n", 1),
        "must_fail": ["current_conn_cleared_on_disconnect"],
    },
]
