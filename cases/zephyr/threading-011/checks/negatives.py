"""Negative tests for threading-011 (periodic control loop with deadlines)."""

_MISS_BLOCK = (
    "        if (elapsed >= CONTROL_PERIOD_MS) {\n"
    "            deadline_misses++;\n"
    '            printk("WARN: deadline miss #%d (took %lld ms)\\n",\n'
    "                   deadline_misses, elapsed);\n"
    "            /* Skip sleep, run next iteration immediately */\n"
    "            next_wakeup = k_uptime_get() + CONTROL_PERIOD_MS;\n"
    "            continue;\n"
    "        }\n"
)

NEGATIVES = [
    {
        # Measures the iteration but never compares it to the period.
        "name": "no_deadline_handling",
        "mutation": lambda code: code.replace(_MISS_BLOCK, "        (void)elapsed;\n", 1),
        "must_fail": ["deadline_miss_detected", "deadline_miss_action"],
    },
]
