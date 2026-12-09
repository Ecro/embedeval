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
