"""Static checks for linux-driver-010 (IRQ-safe locking)."""

from embedeval.check_utils import scoped_contains
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    required_headers = [
        ("linux/module.h", "module_header_included"),
        ("linux/cdev.h", "cdev_header_included"),
        ("linux/fs.h", "fs_header_included"),
        ("linux/interrupt.h", "interrupt_header_included"),
        ("linux/spinlock.h", "spinlock_header_included"),
        ("linux/wait.h", "wait_header_included"),
        ("linux/uaccess.h", "uaccess_header_included"),
    ]
    for header, check_name in required_headers:
        present = scoped_contains(generated_code, header, scope="code_only")
        details.append(
            CheckDetail(
                check_name=check_name,
                passed=present,
                expected=f"#include <{header}> present",
                actual="present" if present else "missing",
                check_type="exact_match",
            )
        )

    for tok, name in [
        ('MODULE_LICENSE("GPL")', "module_license_gpl"),
        ("MODULE_DEVICE_TABLE(of,", "module_device_table_of"),
        ('"vendor,example-ring"', "compatible_string_present"),
    ]:
        present = scoped_contains(generated_code, tok, scope="code_only")
        details.append(
            CheckDetail(
                check_name=name,
                passed=present,
                expected=f"{tok} present",
                actual="present" if present else "missing",
                check_type="exact_match",
            )
        )

    # Registration: the module_platform_driver() macro or its expansion
    # (platform_driver_register() from module_init(), unregister on exit).
    has_macro = scoped_contains(generated_code, "module_platform_driver(", scope="code_only")
    has_manual = all(
        scoped_contains(generated_code, tok, scope="code_only")
        for tok in ("platform_driver_register(", "platform_driver_unregister(", "module_init(")
    )
    details.append(
        CheckDetail(
            check_name="module_platform_driver_macro",
            passed=has_macro or has_manual,
            expected="module_platform_driver() or platform_driver_register() from module_init()",
            actual="macro" if has_macro else ("manual registration" if has_manual else "missing"),
            check_type="exact_match",
        )
    )

    return details
