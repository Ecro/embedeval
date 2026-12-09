"""Seeded bugs the L0/L3 checks of watchdog-002 must catch (tests/test_negatives.py).

Feed period vs timeout are compared as resolved values, so each mutation
changes one side of the relation the way a real answer could get it wrong.
"""

NEGATIVES = [
    {
        "name": "worker_sleep_5s",
        "description": "worker sleeps 5 s between feeds, longer than its 3 s task watchdog timeout",
        "mutation": lambda code: code.replace("k_sleep(K_SECONDS(1));", "k_sleep(K_SECONDS(5));", 1),
        "must_fail": ["feed_period_below_task_wdt_timeout"],
    },
    {
        "name": "add_timeout_300",
        "description": "task watchdog channel timeout 300 ms, shorter than the 1 s feed period",
        "mutation": lambda code: code.replace("task_wdt_add(3000, NULL, NULL)", "task_wdt_add(300, NULL, NULL)", 1),
        "must_fail": ["feed_period_below_task_wdt_timeout"],
    },
]
