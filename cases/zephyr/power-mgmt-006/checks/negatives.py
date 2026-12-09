"""Negative tests for peripheral power gating (power-mgmt-006).

Reference: cases/zephyr/power-mgmt-006/reference/main.c
Checks:    cases/zephyr/power-mgmt-006/checks/behavior.py
"""

NEGATIVES = [
    {
        "name": "unguarded_suspend",
        "description": (
            "SUSPEND issued without checking peripheral_active (req 6): the "
            "peripheral is suspended even when it is already gated"
        ),
        "mutation": lambda code: code.replace(
            "\tif (peripheral_active) {\n\t\tret = pm_device_action_run(dev, PM_DEVICE_ACTION_SUSPEND);",
            "\t{\n\t\tret = pm_device_action_run(dev, PM_DEVICE_ACTION_SUSPEND);",
        ),
        "must_fail": ["state_checked_before_suspend"],
    },
    {
        "name": "unguarded_resume",
        "description": "RESUME issued without checking the tracked state (req 5)",
        "mutation": lambda code: code.replace(
            "\tif (!peripheral_active) {\n\t\tret = pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME);",
            "\t{\n\t\tret = pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME);",
        ),
        "must_fail": ["state_checked_before_resume"],
    },
]

NEGATIVES += [
    {
        "name": "resume_guard_inverted",
        "description": (
            "RESUME issued only when peripheral_active is already true, so a "
            "gated peripheral is never powered up before use (req 5)"
        ),
        "mutation": lambda code: code.replace(
            "\tif (!peripheral_active) {\n\t\tret = pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME);",
            "\tif (peripheral_active) {\n\t\tret = pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME);",
        ),
        "must_fail": ["state_guard_polarity"],
    },
    {
        "name": "active_flag_not_set",
        "description": (
            "peripheral_active is not set after RESUME: the following SUSPEND "
            "guard sees a stale 'inactive' and the peripheral is never gated"
        ),
        "mutation": lambda code: code.replace(
            "\t\tperipheral_active = true;\n\t}\n\n\t/* Use the peripheral */",
            "\t}\n\n\t/* Use the peripheral */",
        ),
        "must_fail": ["active_flag_set_after_resume"],
    },
    {
        "name": "suspend_before_use",
        "description": "the peripheral is gated before the work is done (req 3)",
        "mutation": lambda code: code.replace(
            "\t/* Use the peripheral */\n\tprintk(\"Using peripheral\\n\");\n\n", "", 1
        ).replace(
            "\t\tperipheral_active = false;\n\t}\n\n\treturn 0;",
            "\t\tperipheral_active = false;\n\t}\n\n\tprintk(\"Using peripheral\\n\");\n\n\treturn 0;",
            1,
        ),
        "must_fail": ["work_between_resume_and_suspend"],
    },
]
