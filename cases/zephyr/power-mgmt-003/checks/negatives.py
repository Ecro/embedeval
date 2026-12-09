"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Reference: cases/zephyr/power-mgmt-003/reference/main.c
Each mutation breaks one rule of the duplicate-transition state machine.
"""

NEGATIVES = [
    {
        "name": "dup_suspend_returns_0",
        "description": "a duplicate SUSPEND reports success instead of -EALREADY",
        "mutation": lambda c: c.replace(
            "if (current_state == DEV_STATE_SUSPENDED) {\n\t\t\treturn -EALREADY;",
            "if (current_state == DEV_STATE_SUSPENDED) {\n\t\t\treturn 0;",
            1,
        ),
        "must_fail": ["duplicate_rejected_per_action"],
    },
    {
        "name": "dup_resume_returns_0",
        "description": "a duplicate RESUME reports success instead of -EALREADY",
        "mutation": lambda c: c.replace(
            "if (current_state == DEV_STATE_ACTIVE) {\n\t\t\treturn -EALREADY;",
            "if (current_state == DEV_STATE_ACTIVE) {\n\t\t\treturn 0;",
            1,
        ),
        "must_fail": ["duplicate_rejected_per_action"],
    },
    {
        "name": "suspend_state_not_set",
        "description": "SUSPEND never records the new state, so duplicates go undetected",
        "mutation": lambda c: c.replace("\t\tcurrent_state = DEV_STATE_SUSPENDED;\n", "", 1),
        "must_fail": ["state_recorded_per_action"],
    },
    {
        "name": "resume_state_not_set",
        "description": "RESUME never records the active state",
        "mutation": lambda c: c.replace("\t\tcurrent_state = DEV_STATE_ACTIVE;\n", "", 1),
        "must_fail": ["state_recorded_per_action"],
    },
    {
        "name": "initial_state_suspended",
        "description": "state starts as suspended, so the first SUSPEND is rejected",
        "mutation": lambda c: c.replace(
            "static dev_state_t current_state = DEV_STATE_ACTIVE;",
            "static dev_state_t current_state = DEV_STATE_SUSPENDED;",
            1,
        ),
        "must_fail": ["initial_state_active"],
    },
    {
        "name": "transition_before_check",
        "description": "state assigned before the duplicate check: the first SUSPEND returns -EALREADY",
        "mutation": lambda c: c.replace(
            "\t\tif (current_state == DEV_STATE_SUSPENDED) {\n\t\t\treturn -EALREADY;\n\t\t}\n"
            "\t\tcurrent_state = DEV_STATE_SUSPENDED;",
            "\t\tcurrent_state = DEV_STATE_SUSPENDED;\n"
            "\t\tif (current_state == DEV_STATE_SUSPENDED) {\n\t\t\treturn -EALREADY;\n\t\t}",
            1,
        ),
        "must_fail": ["state_checked_before_update"],
    },
    {
        "name": "resume_check_inverted",
        "description": "RESUME rejects a suspended device and accepts an active one",
        "mutation": lambda c: c.replace(
            "if (current_state == DEV_STATE_ACTIVE) {", "if (current_state == DEV_STATE_SUSPENDED) {", 1
        ),
        "must_fail": ["duplicate_guard_polarity"],
    },
]
