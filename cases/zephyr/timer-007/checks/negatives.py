"""Negative tests for watchdog-fed-by-timer cascaded safety application.

Reference: cases/timer-007/reference/main.c
Checks:    cases/timer-007/checks/behavior.py

The reference:
  - window.max = 3000  (WDT timeout 3000 ms)
  - k_timer_start(&wdt_feed_timer, K_SECONDS(1), K_SECONDS(1))
    → timer period 1 s = 1000 ms  <  3000 ms  ✓

The behavior check (timer_period_less_than_wdt_timeout) does:
  1. Extracts wdt_max from 'window.max = <N>'  → 3000
  2. If K_SECONDS(<N>) found: period_ok = (N * 1000) < wdt_max
  3. If K_MSEC(<N>) found:   period_ok = N < wdt_max

Mutation strategy
-----------------
* period_equals_timeout : changes K_SECONDS(1) → K_SECONDS(3).
  Now period = 3 * 1000 = 3000 ms which is NOT < 3000 ms → check fails.
  (Using the exact token from the reference to guarantee a precise replacement.)
"""

NEGATIVES = [
    {
        "name": "period_equals_timeout",
        "description": (
            "Timer period set equal to WDT timeout (both 3 s) — "
            "no safety margin; watchdog may fire before timer callback runs"
        ),
        # Reference has K_SECONDS(1) twice in k_timer_start call.
        # Replace both occurrences so period = 3000 ms == window.max = 3000 ms.
        "mutation": lambda code: code.replace("K_SECONDS(1)", "K_SECONDS(3)"),
        "must_fail": ["timer_period_less_than_wdt_timeout"],
    },
    {
        "name": "defined_period_exceeds_timeout",
        "description": (
            "Timer period given through #define constants (5000 ms) exceeds the "
            "3000 ms WDT timeout — the check must resolve the macros, not skip them"
        ),
        "mutation": lambda code: code.replace(
            "k_timer_start(&wdt_feed_timer, K_SECONDS(1), K_SECONDS(1));",
            "k_timer_start(&wdt_feed_timer, K_MSEC(FEED_PERIOD_MS), K_MSEC(FEED_PERIOD_MS));",
        ).replace(
            "#include <zephyr/drivers/watchdog.h>\n",
            "#include <zephyr/drivers/watchdog.h>\n\n#define FEED_PERIOD_MS (5U * 1000U)\n",
            1,
        ),
        "must_fail": ["timer_period_less_than_wdt_timeout"],
    },
    # --- Subtle ---
    {
        "name": "period_almost_equals_timeout",
        "mutation": lambda code: code.replace("K_SECONDS(1)", "K_MSEC(2999)"),
        "should_fail": ["timer_period_less_than_wdt_timeout"],
        "bug_description": "Period 2999ms with 3000ms timeout — technically < but 1ms margin is unsafe for real-time",
    },
    {
        "name": "feed_in_main_loop_too",
        "description": "the main loop also feeds the watchdog, so a dead timer goes unnoticed",
        "mutation": lambda code: code.replace(
            '\t\tprintk("System heartbeat\\n");\n',
            '\t\tprintk("System heartbeat\\n");\n\t\twdt_feed(wdt, wdt_channel_id);\n',
            1,
        ),
        "must_fail": ["no_wdt_feed_in_main_loop"],
    },
    # --- feed timing relations (round 2 hardening) ---
    {
        "name": "window_min_nonzero",
        "description": "window.min 1500 ms: the 1 s timer feeds land inside the window minimum and reset the SoC",
        "mutation": lambda code: code.replace(".window.min = 0,", ".window.min = 1500,", 1),
        "must_fail": ["window_min_below_feed_period"],
    },
]
