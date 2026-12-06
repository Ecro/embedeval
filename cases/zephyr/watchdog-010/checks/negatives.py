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
]
