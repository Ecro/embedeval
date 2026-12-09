"""Negative tests for watchdog with multi-thread health monitoring.

Reference: cases/watchdog-005/reference/main.c
Checks:    cases/watchdog-005/checks/behavior.py

The reference:
  - Declares: static volatile int worker_alive;
  - Worker sets worker_alive = 1 in a while(1) loop.
  - Monitor checks 'if (worker_alive)' then resets it to 0 and calls wdt_feed().

wdt_feed_is_conditional follows every repeated wdt_feed() (through helper
calls) back to the conditions guarding it and passes when at least one feed
path requires the health flag to be set.

Mutation strategy
-----------------
* unconditional_feed : replaces the 'if (worker_alive)' guard with 'if (1)',
  so no feed path depends on the flag -> wdt_feed_is_conditional fails.
"""

NEGATIVES = [
    {
        "name": "unconditional_feed",
        "description": (
            "WDT fed unconditionally (always-true guard) instead of checking worker health — "
            "defeats the purpose; a stalled worker will not trigger a reset"
        ),
        # Replace 'if (worker_alive)' with 'if (1)' so the guard keyword is gone.
        # The regex r"if\s*\([^)]*(?:alive|health|flag|worker)[^)]*\)" will no longer match.
        "mutation": lambda code: code.replace("if (worker_alive)", "if (1) /* always feed */"),
        "must_fail": ["wdt_feed_is_conditional"],
    },
    # --- Subtle ---
    {
        "name": "check_and_clear_race",
        "mutation": lambda code: code.replace(
            "atomic_set(&worker_alive, 0);",
            "atomic_set(&worker_alive, 0); /* cleared immediately after check — race window */"
        ) if "atomic_set" in code else code.replace(
            "worker_alive = 0;",
            "worker_alive = 0; /* cleared immediately — race */"
        ),
        "should_fail": ["wdt_feed_is_conditional"],
        "bug_description": "Flag cleared right after check but before feed — thread could die in the gap",
    },
    {
        "name": "feed_without_checking_all_threads",
        "mutation": lambda code: code.replace(
            "worker_alive = 1;",
            "/* worker_alive = 1; — worker never signals health */"
        ),
        "should_fail": ["wdt_feed_is_conditional"],
        "bug_description": "Worker never sets alive flag — monitor's health check is present but worker never signals, so WDT starves even when worker is running",
    },
    {
        "name": "feed_before_health_check",
        "description": "the monitor feeds every iteration before testing the flag",
        "mutation": lambda code: code.replace(
            "\t\tk_sleep(K_SECONDS(1));\n\n\t\tif (worker_alive) {",
            "\t\tk_sleep(K_SECONDS(1));\n\t\twdt_feed(wdt, wdt_channel_id);\n\n\t\tif (worker_alive) {",
            1,
        ),
        "must_fail": ["feed_only_when_worker_alive"],
    },
    {
        "name": "inverted_health_check",
        "description": "the monitor feeds when the alive flag is 0",
        "mutation": lambda code: code.replace("if (worker_alive) {", "if (!worker_alive) {", 1),
        "must_fail": ["feed_only_when_worker_alive"],
    },
    {
        "name": "stalled_branch_feeds",
        "description": "the 'Worker stalled' branch feeds the watchdog too",
        "mutation": lambda code: code.replace(
            'printk("Worker stalled! Not feeding WDT\\n");',
            'printk("Worker stalled! Not feeding WDT\\n");\n\t\t\twdt_feed(wdt, wdt_channel_id);',
            1,
        ),
        "must_fail": ["feed_only_when_worker_alive"],
    },
    {
        "name": "timeout_without_reset",
        "description": "the timeout is installed with WDT_FLAG_RESET_NONE",
        "mutation": lambda code: code.replace(
            ".flags = WDT_FLAG_RESET_SOC", ".flags = WDT_FLAG_RESET_NONE", 1
        ),
        "must_fail": ["timeout_resets_soc"],
    },
    {
        "name": "flag_never_reset",
        "description": "the monitor feeds on the flag but never clears it, so a hung worker still reads alive",
        "mutation": lambda code: code.replace("\t\t\tworker_alive = 0;\n", "", 1),
        "must_fail": ["flag_reset_after_check"],
    },
    {
        "name": "worker_never_sets_flag",
        "description": "the worker loop never sets the alive flag",
        "mutation": lambda code: code.replace("\t\tworker_alive = 1;\n", "", 1),
        "must_fail": ["worker_sets_flag_in_loop"],
    },
    {
        "name": "plain_int_flag",
        "description": "the shared flag is a plain int (neither volatile nor atomic_t)",
        "mutation": lambda code: code.replace(
            "static volatile int worker_alive;", "static int worker_alive;", 1
        ),
        "must_fail": ["health_flag_is_volatile", "health_flag_not_plain_int"],
    },
    # --- feed timing relations (round 2 hardening) ---
    {
        "name": "timeout_800",
        "description": "watchdog timeout 800 ms, shorter than the 1 s check/feed period",
        "mutation": lambda code: code.replace(".window.max = 3000,", ".window.max = 800,", 1),
        "must_fail": ["feed_interval_less_than_wdt_timeout"],
    },
    {
        "name": "main_period_5s",
        "description": "main checks and feeds every 5 s, beyond the 3 s timeout (the worker's 500 ms sleep must not be read as the feed period)",
        "mutation": lambda code: code.replace("\twhile (1) {\n\t\tk_sleep(K_SECONDS(1));\n\n\t\tif (worker_alive)", "\twhile (1) {\n\t\tk_sleep(K_SECONDS(5));\n\n\t\tif (worker_alive)", 1),
        "must_fail": ["feed_interval_less_than_wdt_timeout"],
    },
    {
        "name": "worker_sleep_1500",
        "description": "worker refreshes the flag every 1.5 s while main checks every 1 s, so a healthy worker reads as stalled",
        "mutation": lambda code: code.replace("k_sleep(K_MSEC(500));", "k_sleep(K_MSEC(1500));", 1),
        "must_fail": ["worker_updates_faster_than_check"],
    },
    {
        "name": "flag_init_1",
        "description": "health flag starts at 1, so the first check feeds without proof of life",
        "mutation": lambda code: code.replace("static volatile int worker_alive;", "static volatile int worker_alive = 1;", 1),
        "must_fail": ["health_flag_initially_zero"],
    },
]
