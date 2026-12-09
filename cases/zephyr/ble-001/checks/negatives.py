"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* no_name_in_ad : the device-name AD entry is dropped from ad[], so the
  advertisement no longer carries the name the prompt asks for.
"""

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
]
