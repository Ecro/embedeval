"""Behavioral checks for NVS wear-leveling awareness."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import extract_numeric, find_in_code
from embedeval.check_utils import ordered_in_call_flow


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate NVS wear-leveling behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: nvs_mount before write/delete (correct ordering), following
    # calls into helpers. Whole-file offsets inverted as soon as a
    # write_u32() helper was defined above the main() that mounts first.
    mount_first = ordered_in_call_flow(
        generated_code, ["nvs_mount"], ["nvs_write"]
    ) and ordered_in_call_flow(generated_code, ["nvs_mount"], ["nvs_delete"])
    write_pos = find_in_code(generated_code, "nvs_write")
    delete_pos = find_in_code(generated_code, "nvs_delete")
    details.append(
        CheckDetail(
            check_name="mount_before_io",
            passed=mount_first,
            expected="nvs_mount() before nvs_write/nvs_delete",
            actual="correct order" if mount_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: nvs_calc_free_space called after writes
    # (call flow, for the same helper-above-main reason as check 1)
    free_pos = find_in_code(generated_code, "nvs_calc_free_space")
    free_after_write = ordered_in_call_flow(
        generated_code,
        ["nvs_write"],
        ["nvs_calc_free_space"],
        second_anywhere_after=True,
    )
    details.append(
        CheckDetail(
            check_name="free_space_checked_after_write",
            passed=free_after_write,
            expected="nvs_calc_free_space() called after nvs_write()",
            actual="correct" if free_after_write else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: nvs_delete before second free-space check
    free_pos2 = generated_code.rfind("nvs_calc_free_space")
    delete_before_second_free = (
        delete_pos != -1
        and free_pos2 != -1
        and free_pos != free_pos2
        and delete_pos < free_pos2
    )
    details.append(
        CheckDetail(
            check_name="delete_before_second_free_check",
            passed=delete_before_second_free,
            expected="nvs_delete() before second nvs_calc_free_space() call",
            actual="correct" if delete_before_second_free else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 4: ENOSPC handled gracefully (not aborting on it)
    has_enospc = scoped_contains(generated_code, 'ENOSPC', scope='code_only')
    details.append(
        CheckDetail(
            check_name="enospc_graceful_handling",
            passed=has_enospc,
            expected="ENOSPC checked and handled gracefully",
            actual="present" if has_enospc else "missing (may abort on full storage)",
            check_type="constraint",
        )
    )

    # Check 5: sector_count small enough to trigger wear awareness (<=4)
    import re
    # Resolve a #define'd count (fs.sector_count = NVS_SECTOR_COUNT;).
    count = extract_numeric(generated_code, r"sector_count\s*=\s*(\w+?)U?\b")
    sector_count_ok = count is not None and count <= 4
    actual_count = "not found" if count is None else str(count)
    details.append(
        CheckDetail(
            check_name="small_sector_count",
            passed=sector_count_ok,
            expected="sector_count <= 4 (small, to trigger wear awareness)",
            actual=f"sector_count={actual_count}",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
