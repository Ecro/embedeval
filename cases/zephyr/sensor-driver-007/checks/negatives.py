"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

_Z_CHECK = (
    "\t\tret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Z, &buf[i].z);\n"
    "\t\tif (ret < 0) {\n"
    '\t\t\tprintk("sensor_channel_get(Z) failed at index %d: %d\\n", i, ret);\n'
    "\t\t\treturn ret;\n"
    "\t\t}\n"
)

NEGATIVES = [
    {
        "name": "watermark_error_swallowed",
        "description": "read_fifo_watermark returns 0 when sensor_attr_get fails",
        "mutation": lambda code: code.replace(
            'printk("sensor_attr_get (watermark) failed: %d\\n", ret);\n\t\treturn ret;',
            'printk("sensor_attr_get (watermark) failed: %d\\n", ret);\n\t\treturn 0;',
            1,
        ),
        "must_fail": ["watermark_error_propagated"],
    },
    {
        "name": "z_error_ignored",
        "description": "the Z channel_get result is not checked",
        "mutation": lambda code: code.replace(
            _Z_CHECK,
            "\t\t(void)sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Z, &buf[i].z);\n",
            1,
        ),
        "must_fail": ["burst_read_errors_propagated"],
    },
    {
        "name": "off_by_one_bound",
        "description": "guard admits FIFO_MAX_DEPTH + 1 samples into a FIFO_MAX_DEPTH buffer",
        "mutation": lambda code: code.replace(
            "count > FIFO_MAX_DEPTH)", "count > FIFO_MAX_DEPTH + 1)", 1
        ),
        "must_fail": ["count_guard_exact_bounds"],
    },
    {
        "name": "no_lower_bound",
        "description": "the count <= 0 guard is dropped",
        "mutation": lambda code: code.replace(
            "if (count <= 0 || count > FIFO_MAX_DEPTH) {",
            "if (count > FIFO_MAX_DEPTH) {",
            1,
        ),
        "must_fail": ["count_guard_exact_bounds"],
    },
    {
        "name": "fixed_count_ignores_watermark",
        "description": "the watermark is read but a fixed burst length of 8 is used",
        "mutation": lambda code: code.replace(
            "ret = burst_read_fifo(dev, samples, count);",
            "ret = burst_read_fifo(dev, samples, 8);",
            1,
        ),
        "must_fail": ["burst_length_from_watermark"],
    },
]
