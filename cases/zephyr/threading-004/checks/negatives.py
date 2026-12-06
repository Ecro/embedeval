"""Negative tests for threading-004: priority inheritance mutex.

Reference: cases/zephyr/threading-004/reference/main.c
Checks:    cases/zephyr/threading-004/checks/behavior.py

The reference's low-priority thread locks prio_mutex, sleeps 300 ms holding
it, then unlocks — the window in which the high-priority thread blocks and
priority inheritance must kick in.

Mutation strategy
-----------------
* sleep_after_unlock : the holder unlocks first and sleeps afterwards, so the
  mutex is never held across a reschedule and no inversion can occur.
* no_sleep_under_lock : the holder's sleep is removed entirely; the remaining
  k_sleep calls in other threads must not satisfy the check.
"""



def _unlock_before_sleep(code: str) -> str:
    return code.replace(
        "\tk_sleep(K_MSEC(300));\n", "", 1
    ).replace(
        "\tk_mutex_unlock(&prio_mutex);\n",
        "\tk_mutex_unlock(&prio_mutex);\n\tk_sleep(K_MSEC(300));\n",
        1,
    )


NEGATIVES = [
    {
        "name": "sleep_after_unlock",
        "description": (
            "Low-priority thread releases the mutex before sleeping — the lock is "
            "never held across a context switch, so the inversion scenario never "
            "happens"
        ),
        "mutation": _unlock_before_sleep,
        "must_fail": ["mutex_holder_sleeps_while_locked"],
    },
    {
        "name": "no_sleep_under_lock",
        "description": "Holder does no work under the lock; other threads still sleep",
        "mutation": lambda code: code.replace("\tk_sleep(K_MSEC(300));\n", "", 1),
        "must_fail": ["mutex_holder_sleeps_while_locked"],
    },
]
