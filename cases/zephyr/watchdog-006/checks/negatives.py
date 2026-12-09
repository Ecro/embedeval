"""Seeded bugs the L0/L3 checks of watchdog-006 must catch (tests/test_negatives.py).

Feed period vs timeout are compared as resolved values, so each mutation
changes one side of the relation the way a real answer could get it wrong.
"""

NEGATIVES = [
    {
        "name": "timeout_shorter_than_feed",
        "description": "500 ms timeout against the 1 s feed period; it resets during normal feeding",
        "mutation": lambda code: code.replace(".window.max = 2000,", ".window.max = 500,", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
]
