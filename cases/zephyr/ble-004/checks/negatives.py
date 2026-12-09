"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

REG = "\tbt_conn_cb_register(&conn_callbacks);\n\n"
ADV_END = "\t\tprintk(\"Advertising failed: %d\\n\", err);\n\t\treturn err;\n\t}\n"

NEGATIVES = [
    {
        "name": "conn_err_no_return",
        "description": "continues into get_info / sets flag on failed connection",
        "mutation": lambda code: code.replace("\t\tprintk(\"Connection failed: %d\\n\", err);\n\t\treturn;\n", "\t\tprintk(\"Connection failed: %d\\n\", err);\n", 1),
        "must_fail": ["connected_cb_error_checked"],
    },
    {
        "name": "register_after_adv",
        "description": "registers callbacks after advertising starts (early connection missed)",
        "mutation": lambda code: code.replace(REG, "", 1).replace(ADV_END, ADV_END + "\n" + REG.rstrip("\n") + "\n", 1),
        "must_fail": ["callbacks_registered_before_advertising"],
    },
]
