"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "no_wait_after_force",
        "description": "pm_state_force() followed directly by the wakeup print and k_timer_stop(): "
        "the forced state is only entered at the trailing k_sleep(K_FOREVER), with the timer already stopped",
        "mutation": lambda code: code.replace(
            "\tk_sleep(K_MSEC(SLEEP_DURATION_MS));\n", "", 1
        ),
        "must_fail": ["blocks_after_pm_force"],
    },
    {
        "name": "no_wait_after_force_with_error_branch",
        "description": "the pm_state_force() result is checked (its failure branch stops the timer), "
        "but the success path still prints and stops the timer without blocking",
        "mutation": lambda code: code.replace(
            "\tpm_state_force(0, &(struct pm_state_info){PM_STATE_SUSPEND_TO_RAM, 0, 0});\n",
            "\tif (!pm_state_force(0, &(struct pm_state_info){PM_STATE_SUSPEND_TO_RAM, 0, 0})) {\n"
            "\t\tk_timer_stop(&wakeup_timer);\n"
            "\t\treturn 0;\n"
            "\t}\n",
            1,
        ).replace("\tk_sleep(K_MSEC(SLEEP_DURATION_MS));\n", "", 1),
        "must_fail": ["blocks_after_pm_force"],
    },
    {
        "name": "timer_started_after_force",
        "description": "wakeup timer armed only after the PM state is forced",
        "mutation": lambda code: code.replace(
            "\tk_timer_start(&wakeup_timer, K_MSEC(WAKEUP_TIMER_MS), K_NO_WAIT);\n", "", 1
        ).replace(
            "\tk_sleep(K_MSEC(SLEEP_DURATION_MS));\n",
            "\tk_timer_start(&wakeup_timer, K_MSEC(WAKEUP_TIMER_MS), K_NO_WAIT);\n"
            "\tk_sleep(K_MSEC(SLEEP_DURATION_MS));\n",
            1,
        ),
        "must_fail": ["timer_started_before_pm_force"],
    },
]
