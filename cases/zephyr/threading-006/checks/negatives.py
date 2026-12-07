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
]
