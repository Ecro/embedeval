"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "initial_count_one",
        "description": "semaphore starts at 1: the consumer gets a phantom event at boot",
        "mutation": lambda code: code.replace(
            "K_SEM_DEFINE(event_sem, 0, 1);", "K_SEM_DEFINE(event_sem, 1, 1);"
        ),
    },
    {
        "name": "non_blocking_take",
        "description": "consumer polls with K_NO_WAIT and gives up after 5 tries",
        "mutation": lambda code: code.replace(
            "\t\tk_sem_take(&event_sem, K_FOREVER);\n",
            "\t\tif (k_sem_take(&event_sem, K_NO_WAIT) != 0) {\n\t\t\tcontinue;\n\t\t}\n",
        ),
    },
    {
        "name": "producer_signals_without_delay",
        "description": "producer gives before sleeping, so the first event comes at boot",
        "mutation": lambda code: code.replace(
            "\t\tk_sleep(K_MSEC(200));\n\t\tk_sem_give(&event_sem);",
            "\t\tk_sem_give(&event_sem);\n\t\tk_sleep(K_MSEC(200));",
        ),
    },
    {
        "name": "consumer_reports_twice",
        "description": "consumer reports each event twice",
        "mutation": lambda code: code.replace(
            "\t\tevent_received();", "\t\tevent_received();\n\t\tevent_received();"
        ),
    },
]
