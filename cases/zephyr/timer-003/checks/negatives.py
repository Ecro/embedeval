"""Seeded bugs for timer-003 (one-shot counter alarm), checked at L0/L3.

Runtime bugs are seeded in ztest_negatives.py instead.
"""

NEGATIVES = [
    {
        "name": "callback_null",
        "description": "the alarm config carries a NULL callback",
        "mutation": lambda code: code.replace(
            "\t\t.callback = alarm_callback,\n", "\t\t.callback = NULL,\n", 1
        ),
        "must_fail": ["alarm_callback_not_null"],
    },
    {
        "name": "callback_never_assigned",
        "description": "the alarm config is filled member by member and the "
        "callback is left out",
        "mutation": lambda code: code.replace(
            "\t\t.callback = alarm_callback,\n", "", 1
        ).replace(
            "\tint err = counter_set_channel_alarm(",
            "\talarm_cfg.user_data = NULL; /* alarm_cfg.callback = alarm_callback; */\n"
            "\tint err = counter_set_channel_alarm(",
            1,
        ),
        "must_fail": ["alarm_callback_not_null"],
    },
]
