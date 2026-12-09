"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""


def _thread_b(code: str, old: str, new: str) -> str:
    head, sep, tail = code.partition("void thread_b_entry")
    return head + sep + tail.replace(old, new, 1)


NEGATIVES = [
    {
        "name": "unlock_skipped_on_last_iteration",
        "description": "thread B returns on its last pass still holding the mutex",
        "mutation": lambda code: _thread_b(
            code,
            "\t\tk_mutex_unlock(&counter_mutex);",
            "\t\tif (i == 4) {\n\t\t\treturn;\n\t\t}\n\t\tk_mutex_unlock(&counter_mutex);",
        ),
    },
    {
        "name": "four_iterations",
        "description": "thread B loops 4 times instead of 5",
        "mutation": lambda code: _thread_b(code, "i < 5", "i < 4"),
    },
    {
        "name": "no_sleep_between_iterations",
        "description": "threads never sleep, so each runs its loop back to back",
        "mutation": lambda code: code.replace("\t\tk_sleep(K_MSEC(50));\n", ""),
    },
    {
        "name": "deadlock_on_missing_unlock",
        "description": "thread A never unlocks: thread B blocks forever",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"Thread A: counter=%u\\n\", shared_counter);\n"
            "\t\tk_mutex_unlock(&counter_mutex);",
            "\t\tprintk(\"Thread A: counter=%u\\n\", shared_counter);",
        ),
    },
    {
        "name": "increment_outside_lock",
        "description": "thread B increments before taking the mutex",
        "mutation": lambda code: _thread_b(
            code,
            "\t\tk_mutex_lock(&counter_mutex, K_FOREVER);\n\t\tshared_counter++;",
            "\t\tshared_counter++;\n\t\tk_mutex_lock(&counter_mutex, K_FOREVER);",
        ),
    },
    {
        "name": "no_lock_thread_b",
        "description": "thread B increments without the mutex",
        "mutation": lambda code: _thread_b(
            _thread_b(code, "\t\tk_mutex_lock(&counter_mutex, K_FOREVER);\n", ""),
            "\t\tk_mutex_unlock(&counter_mutex);\n",
            "",
        ),
    },
    {
        "name": "lock_timeout_unchecked",
        "description": "thread A locks with a 10 ms timeout and increments even when it fails",
        "mutation": lambda code: code.replace(
            "k_mutex_lock(&counter_mutex, K_FOREVER);\n\t\tshared_counter++;\n"
            "\t\tprintk(\"Thread A",
            "k_mutex_lock(&counter_mutex, K_MSEC(10));\n\t\tshared_counter++;\n"
            "\t\tprintk(\"Thread A",
            1,
        ),
    },
    {
        "name": "main_does_not_wait",
        "description": "main() sleeps 100 ms instead of joining, then prints and returns",
        "mutation": lambda code: code.replace(
            "\tk_thread_join(thread_a, K_FOREVER);\n\tk_thread_join(thread_b, K_FOREVER);\n",
            "\tk_sleep(K_MSEC(100));\n",
            1,
        ),
    },
]
