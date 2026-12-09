"""Negative tests for the single-fetch accelerometer read (sensor-driver-003).

Each mutation of reference/main.c must make the listed L3 check fail.
Runtime bugs are seeded in ztest_negatives.py instead.
"""

NEGATIVES = [
    {
        "name": "y_get_unchecked",
        "description": "a failed Y-axis sensor_channel_get() is ignored",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n\t\tprintk(\"channel_get ACCEL_Y failed: %d\\n\", ret);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["channel_get_results_checked"],
    },
]
