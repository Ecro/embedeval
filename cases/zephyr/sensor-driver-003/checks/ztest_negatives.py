"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "y_and_z_swapped",
        "description": "Y read into the Z slot and Z into the Y slot",
        "mutation": lambda code: code.replace(
            "SENSOR_CHAN_ACCEL_Y, &xyz[1]", "SENSOR_CHAN_ACCEL_Y, &xyz[2]"
        ).replace("SENSOR_CHAN_ACCEL_Z, &xyz[2]", "SENSOR_CHAN_ACCEL_Z, &xyz[1]"),
    },
    {
        "name": "no_fetch",
        "description": "reads the channels without a new fetch",
        "mutation": lambda code: code.replace(
            "\tint ret = sensor_sample_fetch(dev);\n", "\tint ret = 0;\n"
        ),
    },
    {
        "name": "x_read_twice",
        "description": "the X channel is read into the Y slot",
        "mutation": lambda code: code.replace(
            "SENSOR_CHAN_ACCEL_Y, &xyz[1]", "SENSOR_CHAN_ACCEL_X, &xyz[1]"
        ),
    },
    {
        "name": "xyz_into_first_slot",
        "description": "SENSOR_CHAN_ACCEL_XYZ into xyz[0] only, the rest left as they were",
        "mutation": lambda code: code.replace(
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_X, &xyz[0]);",
            "\tstruct sensor_value all[3];\n\n\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_XYZ, all);\n\txyz[0] = all[0];\n\treturn ret;\n"
            "\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_X, &xyz[0]);",
        ),
    },
    {
        "name": "fetch_unchecked",
        "description": "a failed sensor_sample_fetch() is ignored and read_accel_xyz() returns 0",
        "mutation": lambda code: code.replace(
            "\tint ret = sensor_sample_fetch(dev);\n\n\tif (ret < 0) {\n\t\tprintk(\"sensor_sample_fetch failed: %d\\n\", ret);\n\t\treturn ret;\n\t}",
            "\tint ret;\n\n\t(void)sensor_sample_fetch(dev);",
            1,
        ),
    },
]
