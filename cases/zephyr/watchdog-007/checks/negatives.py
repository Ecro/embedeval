"""Negative tests for watchdog-007: multi-thread watchdog supervision.

Reference: cases/zephyr/watchdog-007/reference/main.c
Checks:    cases/zephyr/watchdog-007/checks/behavior.py

Each of the three workers atomic_set()s its own health flag; the supervisor
feeds the watchdog only when all three are set.

Mutation strategy
-----------------
* worker2_never_reports : worker 2 stops setting its flag. The supervisor can
  then never see all three healthy — or, in a buggy variant, stops checking
  it — and all_threads_set_flags must fail with only two flags written.
* flag_read_but_never_written : worker 2's write becomes a read
  (atomic_get), so &thread2_healthy still appears but only in a read-only op.
"""

NEGATIVES = [
    {
        "name": "worker2_never_reports",
        "description": "Third worker never sets its health flag",
        "mutation": lambda code: code.replace(
            "\t\tatomic_set(&thread2_healthy, 1);\n", "", 1
        ),
        "must_fail": ["all_threads_set_flags"],
    },
    {
        "name": "flag_read_but_never_written",
        "description": "Third worker reads its flag instead of setting it",
        "mutation": lambda code: code.replace(
            "atomic_set(&thread2_healthy, 1);", "(void)atomic_get(&thread2_healthy);", 1
        ),
        "must_fail": ["all_threads_set_flags"],
    },
]
