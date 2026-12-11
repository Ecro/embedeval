"""Negative tests for watchdog-010: watchdog with NVS persistent reboot counter.

Reference: cases/zephyr/watchdog-010/reference/main.c
Checks:    cases/zephyr/watchdog-010/checks/behavior.py

main() reads the reboot counter (read_reboot_count -> nvs_read) before any
path reaches setup_watchdog (-> wdt_install_timeout / wdt_setup), so the
escalation decision is made before the watchdog starts counting.

Mutation strategy
-----------------
* watchdog_armed_before_counter_read : main arms the watchdog first, then reads
  the counter. Both calls go through helpers, so a whole-file offset check
  cannot see the order; nvs_read_before_watchdog_setup must fail.
"""

_READ = "\tret = read_reboot_count(&reboot_count);\n"
_ARM_FIRST = "\tret = setup_watchdog(wdt_dev);\n\tif (ret < 0) {\n\t\treturn ret;\n\t}\n\n"


NEGATIVES = [
    {
        "name": "watchdog_armed_before_counter_read",
        "description": (
            "Watchdog armed before the reboot counter is read — a boot loop "
            "can trip the watchdog before recovery mode is ever chosen"
        ),
        "mutation": lambda code: code.replace(_READ, _ARM_FIRST + _READ, 1),
        "must_fail": ["nvs_read_before_watchdog_setup"],
    },
    {
        "name": "watchdog_armed_in_success_branch_before_read",
        "description": (
            "Watchdog armed before the counter read inside a success test "
            "(if (device_is_ready(...))) — not a failure path, so it counts"
        ),
        "mutation": lambda code: code.replace(
            _READ,
            "\tif (device_is_ready(wdt_dev)) {\n"
            "\t\t(void)setup_watchdog(wdt_dev);\n\t}\n\n"
            + _READ,
            1,
        ),
        "must_fail": ["nvs_read_before_watchdog_setup"],
    },
    {
        "name": "pointer_increment_after_save",
        "description": (
            "(*cnt)++ through a pointer, but only after the counter was "
            "written — the saved value is the old one"
        ),
        "mutation": lambda code: code.replace(
            "\treboot_count++;\n\tret = write_reboot_count(reboot_count);\n",
            "\tret = write_reboot_count(reboot_count);\n"
            "\t{\n\t\tuint32_t *cnt = &reboot_count;\n\n\t\t(*cnt)++;\n\t}\n",
            1,
        ),
        "must_fail": ["counter_incremented_and_saved_before_normal"],
    },
    {
        "name": "recovery_branch_falls_through",
        "description": "Over-threshold branch arms the watchdog but never enters recovery mode",
        "mutation": lambda code: code.replace("\t\trun_recovery_mode(wdt_dev);\n", "", 1),
        "must_fail": ["recovery_branch_does_not_fall_through"],
    },
    {
        "name": "counter_not_incremented",
        "description": "The counter is saved without being incremented",
        "mutation": lambda code: code.replace("\treboot_count++;\n", "", 1),
        "must_fail": ["counter_incremented_and_saved_before_normal"],
    },
    {
        "name": "increment_not_saved",
        "description": "The incremented counter is never written to NVS",
        "mutation": lambda code: code.replace(
            "ret = write_reboot_count(reboot_count);", "ret = 0;", 1
        ),
        "must_fail": ["counter_incremented_and_saved_before_normal"],
    },
    {
        "name": "normal_mode_without_watchdog",
        "description": "Normal mode runs without setting up the watchdog",
        "mutation": lambda code: code.replace(
            "\t/* Step 4: Set up watchdog */\n\tret = setup_watchdog(wdt_dev);\n"
            "\tif (ret < 0) {\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["watchdog_armed_in_normal_mode"],
    },
    {
        "name": "normal_loop_never_feeds",
        "description": "The normal-mode loop never feeds the watchdog",
        "mutation": lambda code: code.replace(
            "\t\twdt_feed(wdt_dev, wdt_channel_id);\n\n\t\t/* Check", "\t\t/* Check", 1
        ),
        "must_fail": ["watchdog_fed_in_normal_mode"],
    },
    {
        "name": "stable_counter_never_written",
        "description": "The stability branch marks the counter cleared without writing NVS",
        "mutation": lambda code: code.replace(
            "\t\t\twrite_reboot_count(count);\n\t\t\tcounter_cleared = true;",
            "\t\t\t(void)count;\n\t\t\tcounter_cleared = true;",
            1,
        ),
        "must_fail": ["counter_cleared_on_normal_path"],
    },
    {
        "name": "counter_cleared_immediately",
        "description": "The counter is cleared on the first loop iteration, with no stability period",
        "mutation": lambda code: code.replace(
            "(k_uptime_get() - start_time) >= STABILITY_PERIOD_MS",
            "(k_uptime_get() - start_time) >= 0",
            1,
        ),
        "must_fail": ["counter_cleared_after_stable_period"],
    },
    # --- feed timing relations (round 2 hardening) ---
    {
        "name": "timeout_shorter_than_feed",
        "description": "#define-d 500 ms timeout against the 1 s feed interval of both modes",
        "mutation": lambda code: code.replace("#define WDT_TIMEOUT_MS      2000", "#define WDT_TIMEOUT_MS      500", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
]
