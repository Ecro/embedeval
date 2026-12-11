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
    {
        "name": "control_thread_low_preempt_priority",
        "description": "the control loop runs at a low preemptive priority",
        "mutation": lambda code: code.replace(
            "#define CONTROL_PRIORITY   -1", "#define CONTROL_PRIORITY   K_PRIO_PREEMPT(10)"
        ),
        "must_fail": ["high_priority_thread"],
    },
    {
        "name": "control_thread_low_numeric_priority",
        "description": "the control loop priority macro resolves to 10",
        "mutation": lambda code: code.replace(
            "#define CONTROL_PRIORITY   -1", "#define CONTROL_PRIORITY   10"
        ),
        "must_fail": ["high_priority_thread"],
    },
    {
        "name": "overrun_no_resync",
        "description": "an overrun skips the sleep but leaves next_wakeup behind, so later "
        "iterations burst to catch up",
        "mutation": lambda code: code.replace(
            "            next_wakeup = k_uptime_get() + CONTROL_PERIOD_MS;\n            continue;",
            "            continue;",
            1,
        ),
        "must_fail": ["overrun_rebases_schedule"],
    },
]

NEGATIVES += [
    {
        "name": "busy_wait_instead_of_miss_check",
        "description": "the miss check is replaced by a busy-wait for the next slot: a "
        "while loop on the clock, but nothing detects or handles an overrun",
        "mutation": lambda code: code.replace(
            _MISS_BLOCK,
            "        (void)elapsed;\n"
            "        while (k_uptime_get() < next_wakeup) {\n"
            "            k_yield();\n"
            "        }\n",
            1,
        ),
        "must_fail": ["deadline_miss_detected", "deadline_miss_action"],
    },
    {
        "name": "timer_status_only_checks_stopped",
        "description": "the loop reads the k_timer expiration count but only tests it "
        "for zero (timer stopped); an overrun (count > 1) goes unnoticed",
        "mutation": lambda code: code.replace(
            _MISS_BLOCK,
            "        (void)elapsed;\n"
            "        uint32_t expired = k_timer_status_get(&control_timer);\n"
            "        if (expired == 0U) {\n"
            "            atomic_inc(&iterations_done);\n"
            "        }\n",
            1,
        ),
        "must_fail": ["deadline_miss_detected"],
    },
    {
        "name": "timer_status_sync_normal_wakeup",
        "description": "k_timer_status_sync() returns >= 1 on every normal period; "
        "testing it for >= 1 does not detect an overrun",
        "mutation": lambda code: code.replace(
            _MISS_BLOCK,
            "        (void)elapsed;\n"
            "        uint32_t periods = k_timer_status_sync(&control_timer);\n"
            "        if (periods >= 1U) {\n"
            "            atomic_inc(&iterations_done);\n"
            "        }\n",
            1,
        ),
        "must_fail": ["deadline_miss_detected"],
    },
]


NEGATIVES += [
    {
        "name": "bare_timer_wait_no_measurement",
        "description": "the loop paces itself with a bare k_timer_status_sync() "
        "wait and reads no time or expiration count",
        "mutation": lambda code: code.replace(
            "k_uptime_get()", "(int64_t)i * CONTROL_PERIOD_MS"
        ).replace(
            "        int64_t start = (int64_t)i * CONTROL_PERIOD_MS;\n",
            "        k_timer_status_sync(&ctl_timer);\n"
            "        int64_t start = (int64_t)i * CONTROL_PERIOD_MS;\n",
            1,
        ),
        "must_fail": ["timing_measurement_used"],
    },
]
