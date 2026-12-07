"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "semaphore_instead_of_mutex",
        "description": "a binary semaphore has no priority inheritance",
        "mutation": lambda code: code.replace(
            "K_MUTEX_DEFINE(prio_mutex);", "K_SEM_DEFINE(prio_mutex, 1, 1);"
        )
        .replace("k_mutex_lock(&prio_mutex, K_FOREVER);", "k_sem_take(&prio_mutex, K_FOREVER);")
        .replace("k_mutex_unlock(&prio_mutex);", "k_sem_give(&prio_mutex);"),
    },
    {
        "name": "high_gives_up_immediately",
        "description": "high tries the lock without waiting, so it never contends",
        "mutation": lambda code: code.replace(
            "\tk_mutex_lock(&prio_mutex, K_FOREVER);\n\tprintk(\"High: acquired mutex\\n\");\n"
            "\tk_mutex_unlock(&prio_mutex);",
            "\tif (k_mutex_lock(&prio_mutex, K_NO_WAIT) == 0) {\n"
            "\t\tprintk(\"High: acquired mutex\\n\");\n\t\tk_mutex_unlock(&prio_mutex);\n\t}",
        ),
    },
    {
        "name": "low_never_releases",
        "description": "low returns without unlocking: high waits forever",
        "mutation": lambda code: code.replace(
            "\tprintk(\"Low: releasing mutex\\n\");\n\tk_mutex_unlock(&prio_mutex);",
            "\tprintk(\"Low: releasing mutex\\n\");",
        ),
    },
    {
        "name": "low_releases_before_work",
        "description": "low drops the mutex before its 300 ms of work",
        "mutation": lambda code: code.replace(
            "\tprintk(\"Low: holding mutex\\n\");\n\tk_sleep(K_MSEC(300));\n"
            "\tprintk(\"Low: releasing mutex\\n\");\n\tk_mutex_unlock(&prio_mutex);",
            "\tprintk(\"Low: holding mutex\\n\");\n\tk_mutex_unlock(&prio_mutex);\n"
            "\tk_sleep(K_MSEC(300));\n\tprintk(\"Low: releasing mutex\\n\");",
        ),
    },
]
