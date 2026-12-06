"""Behavioral checks for multi-thread watchdog monitoring application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import strip_comments, strip_string_literals
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate multi-thread WDT behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: every per-thread health flag is written by some thread.
    # A flag counts as reported when it is written directly
    # (atomic_set(&flag, ...)) or handed by address to anything other than a
    # read-only atomic op — a shared worker_body(id, &flag) helper or a
    # K_THREAD_DEFINE/k_thread_create argument — while the code writes
    # through an atomic_t pointer somewhere. Counting `atomic_set` tokens
    # demanded three copies of the same worker and failed the factored form,
    # and counted tokens inside printk strings.
    stripped_code = strip_string_literals(strip_comments(generated_code))
    write_ops = r"atomic_(?:set|inc|add|or|cas|set_bit)"
    read_only_ops = {"atomic_get", "atomic_clear", "atomic_test_bit", "atomic_ptr_get"}
    flags = set(re.findall(r"\batomic_t\s+(\w+)", stripped_code))
    writes_through_pointer = bool(
        re.search(rf"\b{write_ops}\s*\(\s*(?!&)\w+\s*[,)]", stripped_code)
    )
    reported: set[str] = set()
    for flag in flags:
        if re.search(rf"\b{write_ops}\s*\(\s*&\s*{flag}\b", stripped_code):
            reported.add(flag)
            continue
        if not writes_through_pointer:
            continue
        for ref in re.finditer(rf"&\s*{flag}\b", stripped_code):
            callee = re.search(r"(\w+)\s*\([^()]*$", stripped_code[: ref.start()])
            if callee and callee.group(1) not in read_only_ops:
                reported.add(flag)
                break
    # One array or bitmap of per-thread flags (atomic_t health[N],
    # ATOMIC_DEFINE(health, N)) indexed by worker id is the same design.
    flag_sets = set(re.findall(r"\batomic_t\s+(\w+)\s*\[", stripped_code)) | set(
        re.findall(r"\bATOMIC_DEFINE\s*\(\s*(\w+)", stripped_code)
    )
    flag_set_written = any(
        re.search(rf"\b{write_ops}\s*\(\s*&?\s*{name}\b", stripped_code)
        for name in flag_sets
    )
    all_threads_report = len(reported) >= 3 or flag_set_written
    details.append(
        CheckDetail(
            check_name="all_threads_set_flags",
            passed=all_threads_report,
            expected="at least 3 per-thread atomic flags written by worker threads",
            actual=f"flags written: {sorted(reported)}",
            check_type="constraint",
        )
    )

    # Check 2: wdt_feed called only after checking all flags (supervisor feeds)
    # Heuristic: wdt_feed appears after atomic_get/atomic_clear in code
    wdt_feed_pos = find_in_code(generated_code, "wdt_feed")
    atomic_check_pos = max(
        find_in_code(generated_code, "atomic_get"),
        find_in_code(generated_code, "atomic_clear"),
    )
    feed_after_check = wdt_feed_pos != -1 and atomic_check_pos != -1 and atomic_check_pos < wdt_feed_pos
    details.append(
        CheckDetail(
            check_name="wdt_feed_after_flag_check",
            passed=feed_after_check,
            expected="wdt_feed called after checking/clearing health flags",
            actual="correct order" if feed_after_check else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: K_THREAD_DEFINE or k_thread_create used for worker threads
    has_threads = scoped_contains(generated_code, 'K_THREAD_DEFINE', scope='code_only') or scoped_contains(generated_code, 'k_thread_create', scope='code_only')
    details.append(
        CheckDetail(
            check_name="threads_defined",
            passed=has_threads,
            expected="K_THREAD_DEFINE or k_thread_create used for worker threads",
            actual="present" if has_threads else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Supervisor checks ALL flags before feeding (conditional on all)
    # Check that the code has some && or conditional that covers all 3 flags
    has_all_check = (
        scoped_contains(generated_code, '&&', scope='code_only')
        or (generated_code.count("atomic_get") >= 3)
    )
    details.append(
        CheckDetail(
            check_name="supervisor_checks_all_flags",
            passed=has_all_check,
            expected="Supervisor checks all 3 flags (all-flag AND condition)",
            actual="present" if has_all_check else "missing — may only check some flags",
            check_type="constraint",
        )
    )

    # Check 5: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() called for WDT device",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Cross-platform — no FreeRTOS APIs
    has_freertos = any(
        p in generated_code for p in ["xTaskCreate", "vTaskDelay", "xQueueSend"]
    )
    details.append(
        CheckDetail(
            check_name="no_freertos_apis",
            passed=not has_freertos,
            expected="No FreeRTOS APIs (wrong RTOS)",
            actual="FreeRTOS API found" if has_freertos else "clean",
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
