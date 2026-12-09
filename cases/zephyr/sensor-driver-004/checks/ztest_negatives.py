"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "full_scale_in_g",
        "description": "full scale passed as 4 (m/s^2) instead of 4 g",
        "mutation": lambda code: code.replace(
            "\tsensor_g_to_ms2(4, &fs);", "\tfs.val1 = 4;\n\tfs.val2 = 0;"
        ),
    },
    {
        "name": "odr_10hz",
        "description": "sampling frequency 10 Hz",
        "mutation": lambda code: code.replace(
            "struct sensor_value odr = { .val1 = 100, .val2 = 0 };",
            "struct sensor_value odr = { .val1 = 10, .val2 = 0 };",
        ),
    },
    {
        "name": "full_scale_skipped",
        "description": "only the sampling frequency is set",
        "mutation": lambda code: code.replace(
            "\tret = sensor_attr_set(dev, SENSOR_CHAN_ACCEL_XYZ,\n\t\t\t      SENSOR_ATTR_FULL_SCALE, &fs);",
            "\tret = 0;",
        ),
    },
    {
        "name": "odr_on_gyro",
        "description": "sampling frequency set on the gyroscope channel",
        "mutation": lambda code: code.replace(
            "sensor_attr_set(dev, SENSOR_CHAN_ACCEL_XYZ,\n\t\t\t      SENSOR_ATTR_SAMPLING_FREQUENCY, &odr);",
            "sensor_attr_set(dev, SENSOR_CHAN_GYRO_XYZ,\n\t\t\t      SENSOR_ATTR_SAMPLING_FREQUENCY, &odr);",
        ),
    },
    {
        "name": "odr_ret_unchecked",
        "description": "a failed sampling-frequency attr_set is ignored",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n\t\tprintk(\"Failed to set sampling frequency: %d\\n\", ret);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
    },
    {
        "name": "fs_ret_unchecked",
        "description": "a failed full-scale attr_set is ignored",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n\t\tprintk(\"Failed to set full-scale range: %d\\n\", ret);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
    },
    {
        "name": "configure_result_ignored",
        "description": "main() prints the configured message even when sensor_configure() fails",
        "mutation": lambda code: code.replace(
            "\tret = sensor_configure(dev);\n\tif (ret < 0) {\n\t\treturn ret;\n\t}\n",
            "\t(void)sensor_configure(dev);\n",
            1,
        ),
    },
]
