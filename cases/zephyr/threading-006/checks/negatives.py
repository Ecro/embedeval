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
        "name": "timed_lock_unchecked",
        "description": "thread two takes B with a 1 ms timeout and ignores failure: it works "
        "without B and then unlocks a mutex it does not own",
        "mutation": lambda code: code.replace(
            "\t\tk_mutex_lock(&mutex_b, K_FOREVER);\n\n\t\tprintk(\"Thread two",
            "\t\tk_mutex_lock(&mutex_b, K_MSEC(1));\n\n\t\tprintk(\"Thread two",
            1,
        ),
        "must_fail": ["timed_lock_result_checked"],
    },
]
