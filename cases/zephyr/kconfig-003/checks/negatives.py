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
    # 2026-12-11: both Zephyr 4.1 USB device stacks are accepted (legacy and
    # USB_DEVICE_STACK_NEXT); these guard the pairing of stack and class.
    {
        "name": "next_stack_cdc_class_off",
        "description": "New stack, but its CDC ACM class is turned off.",
        "mutation": lambda code: code.replace(
            "CONFIG_USB_DEVICE_STACK=y\nCONFIG_USB_CDC_ACM=y",
            "CONFIG_USB_DEVICE_STACK_NEXT=y\nCONFIG_USBD_CDC_ACM_CLASS=n",
        ),
        "must_fail": ["usb_cdc_acm_enabled", "all_required_configs_enabled"],
    },
    {
        "name": "next_stack_with_legacy_class",
        "description": "New stack with the legacy CDC ACM class (unmet dependency).",
        "mutation": lambda code: code.replace(
            "CONFIG_USB_DEVICE_STACK=y", "CONFIG_USB_DEVICE_STACK_NEXT=y"
        ),
        "must_fail": ["cdc_acm_requires_usb_device_stack"],
    },
    {
        "name": "both_usb_stacks",
        "description": "Legacy and new USB device stacks enabled together.",
        "mutation": lambda code: code.replace(
            "CONFIG_USB_DEVICE_STACK=y",
            "CONFIG_USB_DEVICE_STACK=y\nCONFIG_USB_DEVICE_STACK_NEXT=y",
        ),
        "must_fail": ["single_usb_device_stack"],
    },
]
