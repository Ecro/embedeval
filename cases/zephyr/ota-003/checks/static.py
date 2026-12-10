"""Static analysis checks for flash_img DFU write."""

import re

from embedeval.check_utils import blank_comments, scoped_contains, strip_string_literals
from embedeval.models import CheckDetail


def _calls(code: str, api: str) -> bool:
    return bool(re.search(rf"\b{api}\s*\(", strip_string_literals(blank_comments(code))))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate flash_img DFU code structure."""
    details: list[CheckDetail] = []

    has_flash_img_h = scoped_contains(generated_code, "zephyr/dfu/flash_img.h", scope="code_only")
    details.append(
        CheckDetail(
            check_name="flash_img_header",
            passed=has_flash_img_h,
            expected="zephyr/dfu/flash_img.h included",
            actual="present" if has_flash_img_h else "missing",
            check_type="exact_match",
        )
    )

    for api, name, what in (
        ("flash_img_init", "flash_img_init_called", "flash_img_init() called"),
        ("flash_img_buffered_write", "flash_img_write_called", "flash_img_buffered_write() called"),
        ("boot_request_upgrade", "upgrade_requested", "boot_request_upgrade() called"),
        ("sys_reboot", "sys_reboot_after_dfu", "sys_reboot() called after the DFU"),
    ):
        ok = _calls(generated_code, api)
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=what,
                actual="present" if ok else "missing",
                check_type="exact_match",
            )
        )

    return details
