"""Seeded bugs the L0/L3 checks of timer-004 must catch.

Reference: cases/zephyr/timer-004/reference/main.c (k_sleep(K_SECONDS(2))).
main_waits_for_work reads the sleep duration as a value (K_MSEC, K_SECONDS,
k_msleep, #defines), so each mutation shortens the wait below the 500 ms delay.
"""

NEGATIVES = [
    {
        "name": "main_sleeps_100ms",
        "description": "main sleeps 100 ms, returning before the 500 ms work runs",
        "mutation": lambda code: code.replace(
            "k_sleep(K_SECONDS(2));", "k_sleep(K_MSEC(100));", 1
        ),
        "must_fail": ["main_waits_for_work"],
    },
    {
        "name": "main_msleeps_defined_200ms",
        "description": "main waits WAIT_MS = 200 ms through k_msleep(), "
        "shorter than the delay",
        "mutation": lambda code: code.replace(
            "k_sleep(K_SECONDS(2));", "k_msleep(WAIT_MS);", 1
        ).replace(
            "#include <zephyr/kernel.h>\n",
            "#include <zephyr/kernel.h>\n\n#define WAIT_MS 200\n",
            1,
        ),
        "must_fail": ["main_waits_for_work"],
    },
    {
        "name": "main_sleeps_zero_seconds",
        "description": "K_SECONDS(0) is no wait at all",
        "mutation": lambda code: code.replace(
            "k_sleep(K_SECONDS(2));", "k_sleep(K_SECONDS(0));", 1
        ),
        "must_fail": ["main_waits_for_work"],
    },
]
