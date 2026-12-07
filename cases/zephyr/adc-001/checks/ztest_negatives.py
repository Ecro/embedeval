"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "raw_not_converted",
        "description": "stores the raw sample instead of millivolts",
        "mutation": lambda code: code.replace(
            "\t\t\tlatest_mv = val_mv;", "\t\t\tlatest_mv = buf;"
        ),
    },
    {
        "name": "read_once",
        "description": "samples once and then only sleeps",
        "mutation": lambda code: code.replace(
            "\t\tk_sleep(K_MSEC(1000));\n\t}\n\n\treturn 0;",
            "\t\tk_sleep(K_FOREVER);\n\t}\n\n\treturn 0;",
        ),
    },
    {
        "name": "wrong_reference_scaling",
        "description": "converts with a hard-coded 10-bit scale",
        "mutation": lambda code: code.replace(
            "\t\t\tlatest_mv = val_mv;", "\t\t\tlatest_mv = (int32_t)buf * 3300 / 1023;"
        ),
    },
    {
        "name": "no_channel_setup",
        "description": "adc_channel_setup_dt() is never called",
        "mutation": lambda code: code.replace(
            "\terr = adc_channel_setup_dt(&adc_channel);", "\terr = 0;"
        ),
    },
]
