"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    {
        "name": "burst_error_falls_through",
        "description": "a failed burst read is printed, then the garbage buffer is parsed and printed",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Burst read failed: %d\\n", ret);\n\t\treturn ret;\n',
            '\t\tprintk("Burst read failed: %d\\n", ret);\n',
        ),
        "must_fail": ["burst_read_error_aborts"],
    },
]

# A first burst read runs before the readiness check.
NEGATIVES += [
    {
        "name": "burst_read_before_ready_check",
        "description": "an initial burst read happens before device_is_ready()",
        "mutation": lambda code: code.replace(
            "\tif (!device_is_ready(i2c_dev)) {",
            "\t(void)i2c_burst_read(i2c_dev, ACCEL_ADDR, ACCEL_OUT_X_L, raw, 1);\n\n"
            "\tif (!device_is_ready(i2c_dev)) {",
            1,
        ),
        "must_fail": ["ready_check_before_burst"],
    },
]
