"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_PUT = (
    "        if (k_msgq_put(&filtered_msgq, &filtered, K_NO_WAIT) != 0) {\n"
    "            int32_t stale;\n"
    "\n"
    "            (void)k_msgq_get(&filtered_msgq, &stale, K_NO_WAIT);\n"
    "            if (k_msgq_put(&filtered_msgq, &filtered, K_NO_WAIT) != 0) {\n"
    "                atomic_inc(&dropped_samples);\n"
    "            }\n"
    "        }\n"
)


def _decimate(n: int):
    """Sensor thread forwards every n-th sample; output thread no longer sleeps 1 s."""

    def mutate(code: str) -> str:
        code = code.replace(
            _PUT,
            f"        if ((++sent % {n}U) == 0U) {{\n    {_PUT}        }}\n",
        )
        code = code.replace(
            "    while (1) {\n        int32_t raw = read_sensor();",
            "    uint32_t sent = 0;\n\n    while (1) {\n        int32_t raw = read_sensor();",
        )
        return code.replace("        k_sleep(K_SECONDS(1));\n", "        k_yield();\n")

    return mutate


NEGATIVES = [
    {
        "name": "equal_thread_priorities",
        "description": "sensor and output threads share one priority, so UART work can delay the read",
        "mutation": lambda code: code.replace(
            "#define OUTPUT_PRIORITY    7", "#define OUTPUT_PRIORITY    5"
        ),
        "must_fail": ["priority_differentiation"],
    },
    {
        "name": "sensor_period_200ms",
        "description": "the sensor is read every 200 ms instead of every 100 ms",
        "mutation": lambda code: code.replace(
            "#define SENSOR_PERIOD_MS   100", "#define SENSOR_PERIOD_MS   200"
        ),
        "must_fail": ["periodic_sensor_read"],
    },
    {
        "name": "output_every_100ms",
        "description": "the output thread transmits every 100 ms instead of every second",
        "mutation": lambda code: code.replace(
            "        k_sleep(K_SECONDS(1));\n", "        k_sleep(K_MSEC(SENSOR_PERIOD_MS));\n"
        ),
        "must_fail": ["uart_output_1s_interval"],
    },
    {
        "name": "forward_every_5th_sample",
        "description": "every 5th 100 ms sample is sent for output: a 500 ms cadence, not 1 s",
        "mutation": _decimate(5),
        "must_fail": ["uart_output_1s_interval"],
    },
    {
        "name": "print_in_sensor_thread",
        "description": "the sensor thread prints each raw sample over the console UART",
        "mutation": lambda code: code.replace(
            "        int32_t raw = read_sensor();\n",
            "        int32_t raw = read_sensor();\n        printk(\"raw=%d\\n\", raw);\n",
        ),
        "must_fail": ["no_blocking_io_in_sensor"],
    },
    {
        "name": "sensor_blocks_on_queue",
        "description": "the sensor thread waits on a full queue until the 1 Hz UART thread drains it",
        "mutation": lambda code: code.replace(
            "        if (k_msgq_put(&filtered_msgq, &filtered, K_NO_WAIT) != 0) {\n",
            "        if (k_msgq_put(&filtered_msgq, &filtered, K_FOREVER) != 0) {\n",
            1,
        ),
        "must_fail": ["sensor_send_non_blocking"],
    },
]

NEGATIVES += [
    {
        "name": "filter_window_5",
        "description": "the moving average runs over the last 5 samples, not 10",
        "mutation": lambda code: code.replace(
            "#define FILTER_LEN         10", "#define FILTER_LEN         5", 1
        ),
        "must_fail": ["circular_buffer_filter"],
    },
    {
        "name": "filter_window_100",
        "description": "the window macro is 100: a modulo by 100 is not a 10-sample window",
        "mutation": lambda code: code.replace(
            "#define FILTER_LEN         10", "#define FILTER_LEN         100", 1
        ),
        "must_fail": ["circular_buffer_filter"],
    },
]
