"""Negative tests for watchdog-007: multi-thread watchdog supervision.

Reference: cases/zephyr/watchdog-007/reference/main.c
Checks:    cases/zephyr/watchdog-007/checks/behavior.py

Each of the three workers atomic_set()s its own health flag; the supervisor
feeds the watchdog only when all three are set.

Mutation strategy
-----------------
* worker2_never_reports : worker 2 stops setting its flag. The supervisor can
  then never see all three healthy — or, in a buggy variant, stops checking
  it — and all_threads_set_flags must fail with only two flags written.
* flag_read_but_never_written : worker 2's write becomes a read
  (atomic_get), so &thread2_healthy still appears but only in a read-only op.
"""

NEGATIVES = [
    {
        "name": "worker2_never_reports",
        "description": "Third worker never sets its health flag",
        "mutation": lambda code: code.replace(
            "\t\tatomic_set(&thread2_healthy, 1);\n", "", 1
        ),
        "must_fail": ["all_threads_set_flags"],
    },
    {
        "name": "flag_read_but_never_written",
        "description": "Third worker reads its flag instead of setting it",
        "mutation": lambda code: code.replace(
            "atomic_set(&thread2_healthy, 1);", "(void)atomic_get(&thread2_healthy);", 1
        ),
        "must_fail": ["all_threads_set_flags"],
    },
    {
        "name": "flag_only_logged_in_nested_call",
        "description": (
            "Worker 0 reports through a pointer helper; worker 2 only logs its "
            "flag from inside printk(..., atomic_get(&flag)) and never sets it"
        ),
        "mutation": lambda code: code.replace(
            "static void worker0(",
            "static void mark(atomic_t *flag)\n{\n\tatomic_set(flag, 1);\n}\n\n"
            "static void worker0(",
            1,
        )
        .replace("atomic_set(&thread0_healthy, 1);", "mark(&thread0_healthy);", 1)
        .replace(
            "atomic_set(&thread2_healthy, 1);",
            'printk("t2=%ld\\n", (long)atomic_get(&thread2_healthy));',
            1,
        ),
        "must_fail": ["all_threads_set_flags"],
    },
    {
        "name": "feed_if_any_flag",
        "description": "Supervisor feeds when any one flag is set",
        "mutation": lambda code: code.replace("if (h0 && h1 && h2) {", "if (h0 || h1 || h2) {", 1),
        "must_fail": ["feed_requires_all_flags"],
    },
    {
        "name": "unhealthy_branch_feeds",
        "description": "The 'unhealthy' else branch also feeds the watchdog",
        "mutation": lambda code: code.replace(
            "\t\t\tprintk(\"Unhealthy thread detected — not feeding WDT\\n\");\n",
            "\t\t\tprintk(\"Unhealthy thread detected — not feeding WDT\\n\");\n"
            "\t\t\twdt_feed(wdt, wdt_channel_id);\n",
            1,
        ),
        "must_fail": ["feed_requires_all_flags"],
    },
    {
        "name": "flags_never_cleared",
        "description": "Flags are never cleared, so a thread that later hangs still counts as healthy",
        "mutation": lambda code: code.replace(
            "\t\t\tatomic_clear(&thread0_healthy);\n"
            "\t\t\tatomic_clear(&thread1_healthy);\n"
            "\t\t\tatomic_clear(&thread2_healthy);\n",
            "",
            1,
        ),
        "must_fail": ["all_flags_cleared"],
    },
    {
        "name": "timeout_without_reset",
        "description": "The timeout is installed with WDT_FLAG_RESET_NONE",
        "mutation": lambda code: code.replace(
            ".flags = WDT_FLAG_RESET_SOC", ".flags = WDT_FLAG_RESET_NONE", 1
        ),
        "must_fail": ["timeout_resets_soc"],
    },
    {
        "name": "feed_before_flag_check",
        "description": "Supervisor feeds at the top of every pass, before reading any flag",
        "mutation": lambda code: code.replace(
            "\t\tk_sleep(K_SECONDS(2));\n",
            "\t\tk_sleep(K_SECONDS(2));\n\t\twdt_feed(wdt, wdt_channel_id);\n",
            1,
        ).replace("\t\t\twdt_feed(wdt, wdt_channel_id);\n\t\t\tprintk(\"All healthy", "\t\t\tprintk(\"All healthy", 1),
        "must_fail": ["wdt_feed_after_flag_check", "feed_requires_all_flags"],
    },
    # --- feed timing relations (round 2 hardening) ---
    {
        "name": "timeout_1000",
        "description": "1 s watchdog timeout, shorter than the 2 s supervisor period",
        "mutation": lambda code: code.replace(".window.max = 5000,", ".window.max = 1000,", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
    {
        "name": "supervisor_period_6s",
        "description": "supervisor checks and feeds every 6 s, beyond the 5 s timeout",
        "mutation": lambda code: code.replace("\t\tk_sleep(K_SECONDS(2));\n", "\t\tk_sleep(K_SECONDS(6));\n", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
]


def _cast_locals(code: str) -> str:
    """Flag snapshots taken with an explicit cast: int hN = (int)atomic_get(...)."""
    for i in range(3):
        code = code.replace(
            f"int h{i} = atomic_get(&thread{i}_healthy);",
            f"int h{i} = (int)atomic_get(&thread{i}_healthy);",
            1,
        )
    return code


NEGATIVES += [
    {
        "name": "cast_locals_feed_if_any_flag",
        "description": "flags snapshot into casted locals, but the feed needs only one of them",
        "mutation": lambda code: _cast_locals(code).replace(
            "if (h0 && h1 && h2) {", "if (h0 || h1 || h2) {", 1
        ),
        "must_fail": ["feed_requires_all_flags"],
    },
    {
        "name": "cast_locals_two_of_three",
        "description": "flags snapshot into casted locals; thread 2's flag is never required",
        "mutation": lambda code: _cast_locals(code).replace(
            "if (h0 && h1 && h2) {", "if (h0 && h1) {", 1
        ),
        "must_fail": ["feed_requires_all_flags"],
    },
]


def _summary_flag(cond: str):
    """The snapshots are combined into a bool first: ok = <cond>; if (ok) feed."""

    def mutate(code: str) -> str:
        return code.replace(
            "if (h0 && h1 && h2) {", f"bool ok = {cond};\n\n\t\tif (ok) {{", 1
        )

    return mutate


NEGATIVES += [
    {
        "name": "summary_bool_any_flag",
        "description": "the snapshots are combined into a bool with ||, so one "
        "healthy thread feeds",
        "mutation": _summary_flag("(h0 != 0) || (h1 != 0) || (h2 != 0)"),
        "must_fail": ["feed_requires_all_flags"],
    },
    {
        "name": "summary_bool_two_of_three",
        "description": "the combined bool leaves thread 2's flag out",
        "mutation": _summary_flag("(h0 != 0) && (h1 != 0)"),
        "must_fail": ["feed_requires_all_flags"],
    },
]
