"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* no_name_in_ad : the device-name AD entry is dropped from ad[], so the
  advertisement no longer carries the name the prompt asks for.
"""

_ENABLE_BLOCK = (
    "\terr = bt_enable(NULL);\n\tif (err) {\n"
    "\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n"
)
_ADV_BLOCK = (
    "\terr = bt_le_adv_start(BT_LE_ADV_CONN, ad, ARRAY_SIZE(ad), NULL, 0);\n"
    "\tif (err) {\n\t\tprintk(\"Advertising failed: %d\\n\", err);\n"
    "\t\treturn err;\n\t}\n"
)


def _adv_before_enable(code: str) -> str:
    """main() starts advertising before bt_enable(); a restart helper that
    advertises is placed above main() so whole-file order looks harmless."""
    if _ENABLE_BLOCK not in code or _ADV_BLOCK not in code:
        return code
    code = code.replace(_ENABLE_BLOCK, "", 1)
    code = code.replace(_ADV_BLOCK, _ADV_BLOCK + "\n" + _ENABLE_BLOCK, 1)
    return code.replace(
        "int main(void)",
        "static int restart_adv(void)\n{\n\treturn bt_le_adv_start("
        "BT_LE_ADV_CONN, ad, ARRAY_SIZE(ad), NULL, 0);\n}\n\nint main(void)",
        1,
    )


NEGATIVES = [
    {
        "name": "no_name_in_ad",
        "description": "advertising data omits the device name",
        "mutation": lambda code: code.replace(
            "\tBT_DATA(BT_DATA_NAME_COMPLETE, CONFIG_BT_DEVICE_NAME,\n"
            "\t\tsizeof(CONFIG_BT_DEVICE_NAME) - 1),\n",
            "",
        ),
        "must_fail": ["device_name_advertised"],
    },
    {
        "name": "bt_enable_unchecked",
        "description": "ignores bt_enable() failure",
        "mutation": lambda code: code.replace("\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n", "\tbt_enable(NULL);\n", 1),
        "must_fail": ["bt_enable_error_check"],
    },
    {
        "name": "adv_before_enable_in_main",
        "description": "main() advertises before bt_enable(); helper above main",
        "mutation": _adv_before_enable,
        "must_fail": ["enable_before_advertise"],
    },
]
