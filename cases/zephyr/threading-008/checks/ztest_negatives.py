"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "low_priority",
        "description": "thread priority 7 instead of < 5",
        "mutation": lambda code: code.replace(
            "#define RT_PRIORITY    2", "#define RT_PRIORITY    7"
        ),
    },
    {
        "name": "sleep_inside_timed_window",
        "description": "do_work() sleeps 20 ms inside the measured window",
        "mutation": lambda code: code.replace(
            "\t/* Prevent compiler from optimizing away the loop */\n\t(void)sum;",
            "\t/* Prevent compiler from optimizing away the loop */\n\t(void)sum;\n"
            "\tk_msleep(20);",
        ),
    },
    {
        "name": "period_1s",
        "description": "sleeps 1000 ms between iterations instead of 100 ms",
        "mutation": lambda code: code.replace("k_sleep(K_MSEC(100));", "k_sleep(K_MSEC(1000));"),
    },
    {
        "name": "reports_once",
        "description": "measures and reports only on the first iteration",
        "mutation": lambda code: code.replace(
            "\t\treport_work_time(us);",
            "\t\tstatic bool reported_once;\n\t\tif (!reported_once) {\n"
            "\t\t\treport_work_time(us);\n\t\t\treported_once = true;\n\t\t}",
        ),
    },
]
