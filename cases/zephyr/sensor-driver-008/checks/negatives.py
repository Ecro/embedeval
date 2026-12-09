"""Negative tests for sensor fusion (sensor-driver-008).

Each mutation of reference/main.c must make the listed L3 check fail.
"""

NEGATIVES = [
    {
        "name": "accel_error_not_propagated",
        "description": "fetch_accel() returns 0 when sensor_sample_fetch() fails",
        "mutation": lambda code: code.replace(
            'printk("Accel fetch failed: %d\\n", ret);\n\t\treturn ret;',
            'printk("Accel fetch failed: %d\\n", ret);\n\t\treturn 0;',
            1,
        ),
        "must_fail": ["fetch_error_propagated"],
    },
    {
        "name": "compute_before_gyro_fetch",
        "description": "compute_orientation() runs between the accel and the gyro fetch",
        "mutation": lambda code: code.replace(
            "\t\tret = fetch_gyro(gyro, &gx, &gy, &gz);",
            "\t\tcompute_orientation(&ax, &ay, &az, &pitch, &roll);\n\n\t\tret = fetch_gyro(gyro, &gx, &gy, &gz);",
            1,
        ).replace(
            "\t\tcompute_orientation(&ax, &ay, &az, &pitch, &roll);\n\n\t\tprintk(\"Pitch",
            "\t\tprintk(\"Pitch",
            1,
        ),
        "must_fail": ["orientation_after_both_fetches"],
    },
    {
        "name": "no_gyro_ready_check",
        "description": "the gyroscope is used without device_is_ready()",
        "mutation": lambda code: code.replace(
            '\tif (!device_is_ready(gyro)) {\n\t\tprintk("Gyroscope not ready\\n");\n\t\treturn -ENODEV;\n\t}\n',
            "",
            1,
        ),
        "must_fail": ["both_devices_ready_checked"],
    },
]
