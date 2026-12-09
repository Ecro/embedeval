"""Seeded bugs the L0/L3 checks of watchdog-008 must catch (tests/test_negatives.py).

Feed period vs timeout are compared as resolved values, so each mutation
changes one side of the relation the way a real answer could get it wrong.
"""

NEGATIVES = [
    {
        "name": "window_max_800",
        "description": "window.max 800 ms, shorter than the 1 s feed period",
        "mutation": lambda code: code.replace(".window.max = 2000,", ".window.max = 800,", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
    {
        "name": "feed_every_3s",
        "description": "feeds every 3 s, beyond the 2 s window",
        "mutation": lambda code: code.replace("k_sleep(K_SECONDS(1));", "k_sleep(K_SECONDS(3));", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
]
