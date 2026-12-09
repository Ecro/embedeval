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
    {
        "name": "printk_in_callback",
        "description": "the alarm callback prints (forbidden in the ISR-context callback)",
        "mutation": lambda code: code.replace(
            "\tcounter_get_value(dev, (uint32_t *)&alarm_ticks);\n}",
            "\tcounter_get_value(dev, (uint32_t *)&alarm_ticks);\n\tprintk(\"alarm at %u\\n\", alarm_ticks);\n}",
            1,
        ),
        "must_fail": ["isr_non_blocking"],
    },
    {
        "name": "sem_in_callback",
        "description": "the alarm callback signals a semaphore (no synchronization primitives allowed)",
        "mutation": lambda code: code.replace(
            "static volatile uint32_t alarm_ticks;",
            "static volatile uint32_t alarm_ticks;\nK_SEM_DEFINE(alarm_sem, 0, 1);",
            1,
        ).replace(
            "\tcounter_get_value(dev, (uint32_t *)&alarm_ticks);\n}",
            "\tcounter_get_value(dev, (uint32_t *)&alarm_ticks);\n\tk_sem_give(&alarm_sem);\n}",
            1,
        ),
        "must_fail": ["isr_non_blocking"],
    },
]
