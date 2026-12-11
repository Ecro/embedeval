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

NEGATIVES += [
    {
        "name": "x_read_before_fetch",
        "description": "the X axis is read before sensor_sample_fetch() samples",
        "mutation": lambda code: code.replace(
            "\tint ret = sensor_sample_fetch(dev);\n",
            "\tint ret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_X, &xyz[0]);\n\n"
            "\tret = sensor_sample_fetch(dev);\n",
            1,
        ),
        "must_fail": ["fetch_before_channel_get"],
    },
]

NEGATIVES += [
    {
        "name": "fetch_per_channel",
        "description": "sensor_sample_fetch() is called again before the Y and Z reads",
        "mutation": lambda code: code.replace(
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Y, &xyz[1]);\n",
            "\t(void)sensor_sample_fetch(dev);\n"
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Y, &xyz[1]);\n",
            1,
        ).replace(
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Z, &xyz[2]);\n",
            "\t(void)sensor_sample_fetch(dev);\n"
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Z, &xyz[2]);\n",
            1,
        ),
        "must_fail": ["single_fetch_per_cycle"],
    },
]
