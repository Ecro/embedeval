"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "delay_50ms",
        "description": "schedules after 50 ms instead of 500 ms",
        "mutation": lambda code: code.replace(
            "k_work_schedule(&my_dwork, K_MSEC(500));", "k_work_schedule(&my_dwork, K_MSEC(50));"
        ),
    },
    {
        "name": "no_delay",
        "description": "submits immediately",
        "mutation": lambda code: code.replace(
            "k_work_schedule(&my_dwork, K_MSEC(500));", "k_work_schedule(&my_dwork, K_NO_WAIT);"
        ),
    },
    {
        "name": "never_scheduled",
        "description": "main never schedules the work",
        "mutation": lambda code: code.replace("\tk_work_schedule(&my_dwork, K_MSEC(500));\n", ""),
    },
    {
        "name": "reschedules_itself",
        "description": "handler reschedules itself, so it runs repeatedly",
        "mutation": lambda code: code.replace(
            "\tdelayed_work_ran();",
            "\tdelayed_work_ran();\n"
            "\tk_work_schedule(k_work_delayable_from_work(work), K_MSEC(500));",
        ),
    },
]
