"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "system_work_queue",
        "description": "work is scheduled on the system work queue, not the custom one",
        "mutation": lambda code: code.replace(
            "k_work_schedule_for_queue(&my_work_q, &my_dwork, K_MSEC(500));",
            "k_work_schedule(&my_dwork, K_MSEC(500));",
        ).replace(
            "k_work_schedule_for_queue(&my_work_q, &my_dwork, K_MSEC(100));",
            "k_work_schedule(&my_dwork, K_MSEC(100));",
        ),
    },
    {
        "name": "no_reschedule",
        "description": "the handler never reschedules itself, so it runs once",
        "mutation": lambda code: code.replace(
            "\tk_work_schedule_for_queue(&my_work_q, &my_dwork, K_MSEC(500));\n", ""
        ),
    },
    {
        "name": "period_1s",
        "description": "reschedules every 1000 ms instead of 500 ms",
        "mutation": lambda code: code.replace("K_MSEC(500)", "K_MSEC(1000)"),
    },
    {
        "name": "no_initial_delay",
        "description": "first run immediately instead of after 100 ms",
        "mutation": lambda code: code.replace(
            "k_work_schedule_for_queue(&my_work_q, &my_dwork, K_MSEC(100));",
            "k_work_schedule_for_queue(&my_work_q, &my_dwork, K_NO_WAIT);",
        ),
    },
    {
        "name": "queue_priority_7",
        "description": "custom queue started at priority 7 instead of 5",
        "mutation": lambda code: code.replace("\t\t\t   5, NULL);", "\t\t\t   7, NULL);"),
    },
]
