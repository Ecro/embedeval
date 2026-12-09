"""Negative tests for watchdog with multi-thread health monitoring.

Reference: cases/watchdog-005/reference/main.c
Checks:    cases/watchdog-005/checks/behavior.py

The reference:
  - Declares: static volatile int worker_alive;
  - Worker sets worker_alive = 1 in a while(1) loop.
  - Monitor checks 'if (worker_alive)' then resets it to 0 and calls wdt_feed().

The behavior check (wdt_feed_is_conditional) uses a regex that looks for:
    if (<pattern matching alive/health/flag/worker>) ... wdt_feed
If wdt_feed appears unconditionally (not guarded by such an if), the check fails.

Mutation strategy
-----------------
* unconditional_feed : replaces the conditional guard with an always-true condition.
  The regex in wdt_feed_is_conditional requires the if-expression to contain
  words like 'alive', 'health', 'flag', or 'worker'.  Replacing 'worker_alive'
  with a literal '1' in the condition means none of those keywords appear in the
  if-expression → wdt_feed_is_conditional fails.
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
]
