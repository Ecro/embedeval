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
]
