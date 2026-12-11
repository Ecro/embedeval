"""Static analysis checks for Zephyr USB CDC ACM Kconfig fragment."""

import re

from embedeval.models import CheckDetail


def _assignments(fragment: str) -> dict[str, str]:
    """``{SYMBOL: value}`` for each assignment; ``# CONFIG_X is not set`` is n."""
    values: dict[str, str] = {}
    for line in fragment.splitlines():
        if m := re.match(r"\s*#\s*CONFIG_(\w+)\s+is not set", line):
            values[m.group(1)] = "n"
        elif m := re.match(r"\s*CONFIG_(\w+)\s*=\s*(.*?)\s*$", line):
            values[m.group(1)] = m.group(2)
    return values


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate USB CDC ACM Kconfig fragment format and required options."""
    details: list[CheckDetail] = []
    lines = [
        line.strip()
        for line in generated_code.strip().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    # Check 1: All lines use CONFIG_ prefix and contain =
    valid_format = all(
        line.startswith("CONFIG_") and "=" in line for line in lines
    )
    details.append(
        CheckDetail(
            check_name="kconfig_format",
            passed=valid_format,
            expected="All lines start with CONFIG_ and contain =",
            actual=f"{len(lines)} lines, format valid: {valid_format}",
            check_type="exact_match",
        )
    )

    # Check 2: a USB device stack enabled. Zephyr 4.1 has two: the legacy
    # USB_DEVICE_STACK and the new USB_DEVICE_STACK_NEXT (the 4.1 cdc_acm
    # sample's default). The prompt names neither, so either counts.
    values = _assignments(generated_code)
    legacy = values.get("USB_DEVICE_STACK") == "y"
    usbd_next = values.get("USB_DEVICE_STACK_NEXT") == "y"
    has_usb_stack = legacy or usbd_next
    details.append(
        CheckDetail(
            check_name="usb_device_stack_enabled",
            passed=has_usb_stack,
            expected="CONFIG_USB_DEVICE_STACK=y or CONFIG_USB_DEVICE_STACK_NEXT=y",
            actual="present" if has_usb_stack else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: the chosen stack's CDC ACM class enabled. Both classes are
    # `default y` under their stack in Zephyr 4.1 (given a zephyr,cdc-acm-uart
    # node), and the prompt only asks for the feature, so leaving the class at
    # its default counts — unless the fragment turns it off (`=n` or
    # `# CONFIG_... is not set`).
    has_cdc_acm = (legacy and values.get("USB_CDC_ACM", "y") == "y") or (
        usbd_next and values.get("USBD_CDC_ACM_CLASS", "y") == "y"
    )
    details.append(
        CheckDetail(
            check_name="usb_cdc_acm_enabled",
            passed=has_cdc_acm,
            expected=(
                "CDC ACM class of the enabled stack on (USB_CDC_ACM / "
                "USBD_CDC_ACM_CLASS, =y or left at its default y)"
            ),
            actual="present" if has_cdc_acm else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: CONFIG_UART_LINE_CTRL=y present
    has_uart_ctrl = any("CONFIG_UART_LINE_CTRL=y" in line for line in lines)
    details.append(
        CheckDetail(
            check_name="uart_line_ctrl_enabled",
            passed=has_uart_ctrl,
            expected="CONFIG_UART_LINE_CTRL=y",
            actual="present" if has_uart_ctrl else "missing",
            check_type="exact_match",
        )
    )

    return details
