"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "period_1s",
        "description": "timer period 1000 ms instead of 500 ms",
        "mutation": lambda code: code.replace(
            "k_timer_start(&my_timer, K_MSEC(500), K_MSEC(500));",
            "k_timer_start(&my_timer, K_MSEC(500), K_MSEC(1000));",
        ),
    },
    {
        "name": "first_expiry_immediate",
        "description": "first expiry at 0 ms instead of 500 ms",
        "mutation": lambda code: code.replace(
            "k_timer_start(&my_timer, K_MSEC(500), K_MSEC(500));",
            "k_timer_start(&my_timer, K_NO_WAIT, K_MSEC(500));",
        ),
    },
    {
        "name": "one_shot",
        "description": "timer started one-shot, so it fires once",
        "mutation": lambda code: code.replace(
            "k_timer_start(&my_timer, K_MSEC(500), K_MSEC(500));",
            "k_timer_start(&my_timer, K_MSEC(500), K_NO_WAIT);",
        ),
    },
    {
        "name": "increments_by_two",
        "description": "expiry adds 2 instead of 1",
        "mutation": lambda code: code.replace("\tcounter++;", "\tcounter += 2;"),
    },
    {
        "name": "timer_started_in_loop",
        "description": "timer restarted every loop pass (2 s), so it keeps resetting",
        "mutation": lambda code: code.replace(
            "\tk_timer_start(&my_timer, K_MSEC(500), K_MSEC(500));\n\n\twhile (1) {",
            "\twhile (1) {\n\t\tk_timer_start(&my_timer, K_MSEC(1500), K_MSEC(500));",
        ),
    },
]
