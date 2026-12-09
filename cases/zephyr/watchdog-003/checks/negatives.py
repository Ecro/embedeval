"""Seeded bugs the L0/L3 checks of watchdog-003 must catch (tests/test_negatives.py).

Feed period vs timeout are compared as resolved values, so each mutation
changes one side of the relation the way a real answer could get it wrong.
"""

NEGATIVES = [
    {
        "name": "window_500",
        "description": "window.max 500 ms; the 1 s feed period resets the board before the stop phase",
        "mutation": lambda code: code.replace(".window.max = 2000,", ".window.max = 500,", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
    {
        "name": "feed_every_3s",
        "description": "the feed loop sleeps 3 s, beyond the 2 s window",
        "mutation": lambda code: code.replace("\t\twdt_feed(wdt, wdt_channel_id);\n\t\tk_sleep(K_SECONDS(1));", "\t\twdt_feed(wdt, wdt_channel_id);\n\t\tk_sleep(K_SECONDS(3));", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
]
