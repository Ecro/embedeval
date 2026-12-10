"""Negative tests for kconfig-003 (USB CDC ACM)."""

import re

NEGATIVES = [
    {
        "name": "cdc_acm_disabled",
        "description": "CDC ACM explicitly turned off — its default y no longer applies.",
        "mutation": lambda code: code.replace("CONFIG_USB_CDC_ACM=y", "CONFIG_USB_CDC_ACM=n"),
        "must_fail": ["usb_cdc_acm_enabled", "all_required_configs_enabled"],
    },
    {
        "name": "cdc_acm_not_set",
        "description": "'# CONFIG_USB_CDC_ACM is not set' assigns n in a fragment.",
        "mutation": lambda code: code.replace("CONFIG_USB_CDC_ACM=y", "# CONFIG_USB_CDC_ACM is not set"),
        "must_fail": ["usb_cdc_acm_enabled", "all_required_configs_enabled"],
    },
    {
        "name": "no_usb_device_stack",
        "description": "No USB device stack: CDC ACM (left at its default) has nothing to enable it.",
        "mutation": lambda code: re.sub(
            r"^CONFIG_USB_(?:DEVICE_STACK|CDC_ACM)=y[ \t]*$\n?", "", code, flags=re.MULTILINE
        ),
        "must_fail": ["usb_device_stack_enabled", "usb_cdc_acm_enabled", "all_required_configs_enabled"],
    },
]
