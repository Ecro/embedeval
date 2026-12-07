"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "values_not_incremented",
        "description": "producer sends the same value every time",
        "mutation": lambda code: code.replace("msg.value = count++;", "msg.value = count;"),
    },
    {
        "name": "starts_at_one",
        "description": "values start at 1 instead of 0",
        "mutation": lambda code: code.replace("msg.value = count++;", "msg.value = ++count;"),
    },
    {
        "name": "no_delay_queue_overflows",
        "description": "producer never sleeps; a full queue drops values",
        "mutation": lambda code: code.replace("\t\tk_sleep(K_MSEC(100));\n", "\t\tk_yield();\n"),
    },
    {
        "name": "consumer_skips_reports",
        "description": "consumer reports only every other value",
        "mutation": lambda code: code.replace(
            "\t\t\tconsume_value(msg.value);",
            "\t\t\tif ((msg.value & 1) == 0) {\n\t\t\t\tconsume_value(msg.value);\n\t\t\t}",
        ),
    },
    {
        "name": "consumer_takes_two_reports_one",
        "description": "consumer dequeues a second message and reports only that one",
        "mutation": lambda code: code.replace(
            "if (k_msgq_get(&my_msgq, &msg, K_FOREVER) == 0) {",
            "if (k_msgq_get(&my_msgq, &msg, K_FOREVER) == 0 && (k_msgq_get(&my_msgq, &msg, K_MSEC(150)) == 0)) {",
        ),
    },
]
