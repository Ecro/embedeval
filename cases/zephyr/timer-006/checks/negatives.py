"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "relative_alarm_from_absolute_reading",
        "description": "alarm ticks = initial counter value + offset with relative flags: "
        "the alarm fires 'initial' ticks too late",
        "mutation": lambda code: code.replace(
            ".ticks = counter_us_to_ticks(counter, 1000),",
            ".ticks = initial_ticks + counter_us_to_ticks(counter, 1000),",
        ),
        "must_fail": ["relative_alarm_offset"],
    },
]
