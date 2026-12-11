"""Negative tests for kconfig-002 (BLE Mesh fragment)."""

NEGATIVES = [
    # 2026-12-11: CONFIG_BT_HCI may be left at its default (it is the default
    # of BT_STACK_SELECTION); these guard against turning the HCI layer off.
    {
        "name": "hci_turned_off",
        "description": "HCI-based stack explicitly disabled.",
        "mutation": lambda code: code.replace("CONFIG_BT_HCI=y", "CONFIG_BT_HCI=n"),
        "must_fail": [
            "bt_hci_enabled",
            "bt_requires_hci",
            "all_required_configs_enabled",
        ],
    },
    {
        "name": "hci_not_set",
        "description": "'# CONFIG_BT_HCI is not set' assigns n in a fragment.",
        "mutation": lambda code: code.replace(
            "CONFIG_BT_HCI=y", "# CONFIG_BT_HCI is not set"
        ),
        "must_fail": [
            "bt_hci_enabled",
            "bt_requires_hci",
            "all_required_configs_enabled",
        ],
    },
    {
        "name": "custom_stack_selected",
        "description": "A custom non-HCI stack replaces the HCI layer.",
        "mutation": lambda code: code.replace("CONFIG_BT_HCI=y", "CONFIG_BT_CUSTOM=y"),
        "must_fail": [
            "bt_hci_enabled",
            "bt_requires_hci",
            "all_required_configs_enabled",
        ],
    },
]
