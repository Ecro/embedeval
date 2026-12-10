"""Static analysis checks for full OTA flow with rollback safety."""

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, scoped_contains, strip_string_literals
import re


def _calls(code: str, api: str) -> bool:
    return bool(re.search(rf"\b{api}\s*\(", strip_string_literals(blank_comments(code))))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate full OTA state machine code structure."""
    details: list[CheckDetail] = []

    has_mcuboot_h = scoped_contains(generated_code, 'dfu/mcuboot.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="mcuboot_header",
            passed=has_mcuboot_h,
            expected="zephyr/dfu/mcuboot.h included",
            actual="present" if has_mcuboot_h else "missing",
            check_type="exact_match",
        )
    )

    has_flash_img_h = scoped_contains(generated_code, 'zephyr/dfu/flash_img.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="flash_img_header",
            passed=has_flash_img_h,
            expected="zephyr/dfu/flash_img.h included",
            actual="present" if has_flash_img_h else "missing",
            check_type="exact_match",
        )
    )

    # Check all five state enum values are present
    states = ["OTA_IDLE", "OTA_DOWNLOADING", "OTA_VERIFYING", "OTA_REBOOTING", "OTA_CONFIRMING"]
    all_states = all(s in generated_code for s in states)
    details.append(
        CheckDetail(
            check_name="all_five_states",
            passed=all_states,
            expected="All 5 OTA states defined: IDLE, DOWNLOADING, VERIFYING, REBOOTING, CONFIRMING",
            actual="all present" if all_states else f"missing: {[s for s in states if s not in generated_code]}",
            check_type="exact_match",
        )
    )

    has_init = _calls(generated_code, 'flash_img_init')
    details.append(
        CheckDetail(
            check_name="flash_img_init_called",
            passed=has_init,
            expected="flash_img_init() called in download phase",
            actual="present" if has_init else "missing",
            check_type="exact_match",
        )
    )

    has_done = _calls(generated_code, 'boot_request_upgrade')
    details.append(
        CheckDetail(
            check_name="upgrade_requested",
            passed=has_done,
            expected="boot_request_upgrade() called in verify phase",
            actual="present" if has_done else "missing",
            check_type="exact_match",
        )
    )

    has_confirmed = scoped_contains(generated_code, 'boot_is_img_confirmed', scope='code_only')
    details.append(
        CheckDetail(
            check_name="img_confirmed_check",
            passed=has_confirmed,
            expected="boot_is_img_confirmed() checked in confirm phase",
            actual="present" if has_confirmed else "missing",
            check_type="exact_match",
        )
    )

    has_write_confirmed = scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
    details.append(
        CheckDetail(
            check_name="write_img_confirmed",
            passed=has_write_confirmed,
            expected="boot_write_img_confirmed() called after self-test",
            actual="present" if has_write_confirmed else "missing",
            check_type="exact_match",
        )
    )

    has_reboot = scoped_contains(generated_code, 'sys_reboot', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sys_reboot",
            passed=has_reboot,
            expected="sys_reboot() called in reboot phase",
            actual="present" if has_reboot else "missing",
            check_type="exact_match",
        )
    )

    return details
