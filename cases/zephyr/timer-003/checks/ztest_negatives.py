"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "ticks_for_100ms",
        "description": "converts 100000 us instead of 1000000 us",
        "mutation": lambda code: code.replace(
            "counter_us_to_ticks(counter_dev, 1000000U)",
            "counter_us_to_ticks(counter_dev, 100000U)",
        ),
    },
    {
        "name": "alarm_after_3s",
        "description": "converts 3000000 us: the alarm fires after main() has returned",
        "mutation": lambda code: code.replace(
            "counter_us_to_ticks(counter_dev, 1000000U)",
            "counter_us_to_ticks(counter_dev, 3000000U)",
        ),
    },
    {
        "name": "alarm_never_set",
        "description": "the alarm is configured but never armed",
        "mutation": lambda code: code.replace(
            "int err = counter_set_channel_alarm(counter_dev, 0, &alarm_cfg);",
            "int err = 0;\n\t(void)alarm_cfg;",
        ),
    },
    {
        "name": "callback_not_reporting",
        "description": "callback missing from the alarm config",
        "mutation": lambda code: code.replace(
            "\t\t.callback = alarm_callback,\n", "\t\t.callback = NULL,\n"
        ),
    },
]
