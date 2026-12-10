"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "only_one_thread_started",
        "description": "only one thread is defined, so the mutexes are never contended",
        "mutation": lambda code: code.replace(
            "K_THREAD_DEFINE(t2_tid, STACK_SIZE, thread_two, NULL, NULL, NULL, PRIORITY, 0, 0);\n",
            "",
        ),
        "must_fail": ["two_thread_functions"],
    },
    {
        "name": "print_after_release",
        "description": "thread one prints after releasing both mutexes",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Thread one working\\n");\n'
            "\t\tk_sleep(K_MSEC(10));\n\n"
            "\t\t/* Unlock in REVERSE order: B first, then A */\n"
            "\t\tk_mutex_unlock(&mutex_b);\n"
            "\t\tk_mutex_unlock(&mutex_a);\n",
            "\t\tk_sleep(K_MSEC(10));\n\n"
            "\t\tk_mutex_unlock(&mutex_b);\n"
            "\t\tk_mutex_unlock(&mutex_a);\n"
            '\t\tprintk("Thread one working\\n");\n',
            1,
        ),
        "must_fail": ["prints_while_holding_both"],
    },
    {
        # A timed lock of B taken while holding A cannot fail (B is only ever
        # taken under A and released before it), so that is accepted; the
        # outer lock of A has no such guard.
        "name": "timed_lock_unchecked",
        "description": "thread two takes A with a 1 ms timeout and ignores failure: it works "
        "without A and then unlocks a mutex it does not own",
        "mutation": lambda code: code.replace(
            "\t\t/* SAME lock order as thread_one — prevents deadlock */\n"
            "\t\tk_mutex_lock(&mutex_a, K_FOREVER);",
            "\t\t/* SAME lock order as thread_one — prevents deadlock */\n"
            "\t\tk_mutex_lock(&mutex_a, K_MSEC(1));",
            1,
        ),
        "must_fail": ["timed_lock_result_checked"],
    },
    {
        "name": "inner_no_wait_lock_with_early_gate_release",
        "description": "thread one releases A before B, so thread two can hold A while B is "
        "still taken; its unchecked K_NO_WAIT lock of B then fails silently",
        "mutation": lambda code: code.replace(
            "\t\tk_mutex_unlock(&mutex_b);\n\t\tk_mutex_unlock(&mutex_a);\n",
            "\t\tk_mutex_unlock(&mutex_a);\n\t\tk_mutex_unlock(&mutex_b);\n",
            1,
        ).replace(
            "\t\tk_mutex_lock(&mutex_b, K_FOREVER);\n\n\t\tprintk(\"Thread two",
            "\t\tk_mutex_lock(&mutex_b, K_NO_WAIT);\n\n\t\tprintk(\"Thread two",
            1,
        ),
        "must_fail": ["timed_lock_result_checked"],
    },
]
