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
    {
        "name": "adv_count_hardcoded_wrong",
        "description": "advertises only the first AD entry (count 1 for a 2-entry ad[])",
        "mutation": lambda code: code.replace("ad, ARRAY_SIZE(ad), NULL, 0)", "ad, 1, NULL, 0)", 1),
        "must_fail": ["array_size_used"],
    },
    {
        "name": "adv_count_sizeof_bytes",
        "description": "passes sizeof(ad) (bytes) instead of the entry count",
        "mutation": lambda code: code.replace("ad, ARRAY_SIZE(ad), NULL, 0)", "ad, sizeof(ad), NULL, 0)", 1),
        "must_fail": ["array_size_used"],
    },
]
