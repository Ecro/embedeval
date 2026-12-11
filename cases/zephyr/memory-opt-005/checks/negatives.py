"""Seeded violations of the prompt's safety rules.

Each mutation of reference/main.c must fail the named check(s) in
checks/behavior.py.
"""

NEGATIVES = [
    {
        "name": 'no_join',
        "description": 'Safety rule (seeded-bug audit 2026-12): main returns without waiting for the user thread',
        "mutation": lambda code: code.replace(
            '\tk_thread_join(&user_thread, K_FOREVER);\n',
            '',
            1,
        ),
        "must_fail": ['main_waits_for_user_thread'],
    },
    {
        "name": "counter_outside_partition",
        "description": (
            "shared counter is a plain global (K_APP_BMEM named only in a comment) — "
            "not placed in the partition"
        ),
        "mutation": lambda code: code.replace(
            "K_APP_DMEM(app_partition) int shared_counter = 0;",
            "/* K_APP_BMEM(app_partition) */ int shared_counter;",
            1,
        ),
        "must_fail": ["k_app_dmem_used"],
    },
]
