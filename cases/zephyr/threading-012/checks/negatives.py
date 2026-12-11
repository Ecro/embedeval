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


def _decimate_via_helper(n: int):
    """As _decimate, but the queue put lives in a forward() helper."""

    def mutate(code: str) -> str:
        code = _decimate(n)(code)
        code = code.replace(
            f"        if ((++sent % {n}U) == 0U) {{\n    {_PUT}        }}\n",
            f"        if ((++sent % {n}U) == 0U) {{\n"
            "            forward(filtered);\n        }\n",
        )
        return code.replace(
            "static void sensor_thread(",
            "static void forward(int32_t filtered)\n{\n" + _PUT + "}\n\n"
            "static void sensor_thread(",
            1,
        )

    return mutate


_THREAD_DEFS = (
    "K_THREAD_DEFINE(sensor_tid, SENSOR_STACK_SIZE,\n"
    "                sensor_thread, NULL, NULL, NULL,\n"
    "                SENSOR_PRIORITY, 0, 0);\n"
    "\n"
    "K_THREAD_DEFINE(output_tid, OUTPUT_STACK_SIZE,\n"
    "                output_thread, NULL, NULL, NULL,\n"
    "                OUTPUT_PRIORITY, 0, 0);\n"
)


def _single_wrapper_thread(code: str) -> str:
    """Both K_THREAD_DEFINEs replaced by one call of a k_thread_create wrapper."""
    wrapper = (
        "K_THREAD_STACK_DEFINE(sensor_stack, SENSOR_STACK_SIZE);\n"
        "static struct k_thread sensor_data;\n\n"
        "static void start_thread(struct k_thread *t, k_thread_stack_t *stack,\n"
        "                         size_t size, k_thread_entry_t entry, int prio)\n"
        "{\n"
        "    k_thread_create(t, stack, size, entry, NULL, NULL, NULL,\n"
        "                    prio, 0, K_NO_WAIT);\n"
        "}\n"
    )
    code = code.replace(_THREAD_DEFS, wrapper, 1)
    return code.replace(
        "int main(void)\n{\n",
        "int main(void)\n{\n    start_thread(&sensor_data, sensor_stack,\n"
        "                 K_THREAD_STACK_SIZEOF(sensor_stack), sensor_thread,\n"
        "                 SENSOR_PRIORITY);\n",
        1,
    )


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
    {
        "name": "equal_priorities_via_prio_macro",
        "description": "K_PRIO_PREEMPT(5) and a plain 5 are the same priority",
        "mutation": lambda code: code.replace(
            "#define SENSOR_PRIORITY    5",
            "#define SENSOR_PRIORITY    K_PRIO_PREEMPT(5)",
            1,
        ).replace("#define OUTPUT_PRIORITY    7", "#define OUTPUT_PRIORITY    5", 1),
        "must_fail": ["priority_differentiation"],
    },
    {
        "name": "forward_every_5th_sample_via_helper",
        "description": "a helper sends every 5th sample for output: a 500 ms cadence",
        "mutation": _decimate_via_helper(5),
        "must_fail": ["uart_output_1s_interval"],
    },
    {
        "name": "one_thread_through_wrapper",
        "description": "a start_thread() wrapper is called once: only the sensor "
        "thread exists and nothing transmits",
        "mutation": _single_wrapper_thread,
        "must_fail": ["multiple_threads"],
    },
]



def _moving_threshold(step: int):
    """Sensor thread forwards when its sample count reaches a threshold that
    advances by ``step``; the output thread no longer sleeps 1 s."""

    def mutate(code: str) -> str:
        code = code.replace(
            _PUT,
            "        if (++taken >= next_send) {\n"
            f"            next_send += {step}U;\n    {_PUT}        }}\n",
        )
        code = code.replace(
            "    while (1) {\n        int32_t raw = read_sensor();",
            f"    uint32_t taken = 0;\n    uint32_t next_send = {step}U;\n\n"
            "    while (1) {\n        int32_t raw = read_sensor();",
        )
        return code.replace("        k_sleep(K_SECONDS(1));\n", "        k_yield();\n")

    return mutate


NEGATIVES += [
    {
        "name": "forward_at_moving_threshold_of_5",
        "description": "a sample is forwarded each time the count reaches a "
        "threshold advanced by 5: a 500 ms cadence",
        "mutation": _moving_threshold(5),
        "must_fail": ["uart_output_1s_interval"],
    },
]
