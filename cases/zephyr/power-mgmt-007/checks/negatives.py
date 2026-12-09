"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "lock_after_active_period",
        "description": "the network work runs before the deep-sleep lock is taken",
        "mutation": lambda code: code.replace(
            "\tstart_network_activity();\n\n\t/* Simulate active network period */\n\tk_sleep(K_MSEC(500));\n",
            "\t/* Simulate active network period */\n\tk_sleep(K_MSEC(500));\n\n\tstart_network_activity();\n",
            1,
        ),
        "must_fail": ["network_work_inside_lock"],
    },
    {
        "name": "release_before_active_period",
        "description": "the lock is released before the network work",
        "mutation": lambda code: code.replace(
            "\t/* Simulate active network period */\n\tk_sleep(K_MSEC(500));\n\n\tstop_network_activity();\n",
            "\tstop_network_activity();\n\n\t/* Simulate active network period */\n\tk_sleep(K_MSEC(500));\n",
            1,
        ),
        "must_fail": ["network_work_inside_lock"],
    },
    {
        "name": "put_state_mismatch",
        "description": "lock_put releases PM_STATE_STANDBY; the SUSPEND_TO_RAM lock leaks",
        "mutation": lambda code: code.replace(
            "pm_policy_state_lock_put(PM_STATE_SUSPEND_TO_RAM, PM_ALL_SUBSTATES);",
            "pm_policy_state_lock_put(PM_STATE_STANDBY, PM_ALL_SUBSTATES);",
            1,
        ),
        "must_fail": ["lock_put_matches_get_state"],
    },
]
