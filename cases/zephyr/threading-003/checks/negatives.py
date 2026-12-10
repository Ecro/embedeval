"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "give_in_tight_loop",
        "description": "the producer never sleeps: all 5 signals are given back to back",
        "mutation": lambda code: code.replace("\t\tk_sleep(K_MSEC(200));\n", "", 1),
        "must_fail": ["producer_sleeps_before_signal"],
    },
]
