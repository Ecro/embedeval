"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

BTEN = "\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n"

NEGATIVES = [
    {
        "name": "bt_enable_unchecked",
        "description": "ignores bt_enable() failure",
        "mutation": lambda code: code.replace(BTEN, "\tbt_enable(NULL);\n", 1),
        "must_fail": ["error_handling"],
    },
    {
        "name": "adv_start_unchecked",
        "description": "prints success even if advertising failed",
        "mutation": lambda code: code.replace("\terr = bt_le_adv_start(BT_LE_ADV_NCONN, ad, ARRAY_SIZE(ad), NULL, 0);\n\tif (err) {\n\t\tprintk(\"Advertising failed: %d\\n\", err);\n\t\treturn err;\n\t}\n", "\tbt_le_adv_start(BT_LE_ADV_NCONN, ad, ARRAY_SIZE(ad), NULL, 0);\n", 1),
        "must_fail": ["error_handling"],
    },
]
