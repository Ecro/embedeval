"""Negative tests for sensor data-ready trigger (sensor-driver-002).

Each mutation of reference/main.c must make the listed check fail.
"""

NEGATIVES = [
    {
        "name": "cb_fetch_unchecked",
        "description": "callback ignores a failed sensor_sample_fetch() and prints a stale value",
        "mutation": lambda code: code.replace(
            "\tret = sensor_sample_fetch(dev);\n\tif (ret < 0) {\n\t\tprintk(\"Trigger fetch failed: %d\\n\", ret);\n\t\treturn;\n\t}",
            "\t(void)sensor_sample_fetch(dev);",
            1,
        ),
        "must_fail": ["callback_fetch_result_checked"],
    },
    {
        "name": "cb_get_unchecked",
        "description": "callback prints an uninitialised value when sensor_channel_get() fails",
        "mutation": lambda code: code.replace(
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_AMBIENT_TEMP, &val);\n\tif (ret < 0) {\n\t\tprintk(\"Trigger channel_get failed: %d\\n\", ret);\n\t\treturn;\n\t}",
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_AMBIENT_TEMP, &val);",
            1,
        ),
        "must_fail": ["callback_channel_get_result_checked"],
    },
]
