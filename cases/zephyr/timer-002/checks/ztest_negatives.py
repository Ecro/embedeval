"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "periodic_timer",
        "description": "timer repeats every second instead of firing once",
        "mutation": lambda code: code.replace(
            "k_timer_start(&my_timer, K_MSEC(1000), K_NO_WAIT);",
            "k_timer_start(&my_timer, K_MSEC(1000), K_MSEC(1000));",
        ),
    },
    {
        "name": "work_done_in_isr",
        "description": "expiry calls the handler directly instead of submitting work",
        "mutation": lambda code: code.replace(
            "\tk_work_submit(&my_work);", "\twork_handler(&my_work);"
        ),
    },
    {
        "name": "fires_at_100ms",
        "description": "one-shot at 100 ms instead of 1 s",
        "mutation": lambda code: code.replace(
            "k_timer_start(&my_timer, K_MSEC(1000), K_NO_WAIT);",
            "k_timer_start(&my_timer, K_MSEC(100), K_NO_WAIT);",
        ),
    },
    {
        "name": "timer_never_started",
        "description": "main never starts the timer",
        "mutation": lambda code: code.replace(
            "\tk_timer_start(&my_timer, K_MSEC(1000), K_NO_WAIT);\n", ""
        ),
    },
]
