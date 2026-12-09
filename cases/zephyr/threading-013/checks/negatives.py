"""Negative tests for threading-013 (shared-memory IPC handshake)."""

_DATA = (
    "        shared_region.sensor_value = 100u + i * 10u;\n"
    "        shared_region.sequence = i;\n"
    "        barrier_dmem_fence_full();\n"
    "        shared_region.flag = 1;\n"
)


NEGATIVES = [
    {
        # Publishes before the payload is written: the consumer can read
        # a half-written sample.
        "name": "flag_set_before_data",
        "mutation": lambda code: code.replace(
            _DATA,
            "        shared_region.flag = 1;\n"
            "        barrier_dmem_fence_full();\n"
            "        shared_region.sensor_value = 100u + i * 10u;\n"
            "        shared_region.sequence = i;\n",
            1,
        ),
        "must_fail": ["data_before_flag"],
    },
    {
        "name": "consumer_never_clears_flag",
        "mutation": lambda code: code.replace("        shared_region.flag = 0;\n", "", 1),
        "must_fail": ["flag_cleared_after_read"],
    },
    {
        "name": "flag_not_volatile",
        "mutation": lambda code: code.replace("    volatile int flag;", "    int flag;", 1),
        "must_fail": ["volatile_on_shared_flags"],
    },
]
