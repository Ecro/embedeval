"""Seeded bugs the L0/L3 checks of watchdog-001 must catch (tests/test_negatives.py).

Feed period vs timeout are compared as resolved values, so each mutation
changes one side of the relation the way a real answer could get it wrong.
"""

NEGATIVES = [
    {
        "name": "feed_slower_than_timeout",
        "description": "feeds every 3 s against the 2 s timeout, so the board resets in normal operation",
        "mutation": lambda code: code.replace("k_sleep(K_SECONDS(1));", "k_sleep(K_SECONDS(3));", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
]
