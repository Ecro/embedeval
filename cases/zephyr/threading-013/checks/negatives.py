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
    {
        "name": "producer_ignores_handshake",
        "description": "producer overwrites the slot without waiting for the consumer to clear the flag",
        "mutation": lambda code: code.replace(
            "        while (shared_region.flag != 0) {\n            k_yield();\n        }\n", "", 1
        ),
        "must_fail": ["producer_waits_for_free_slot"],
    },
    {
        "name": "consumer_clears_before_read",
        "description": "consumer releases the slot before copying the data",
        "mutation": lambda code: code.replace(
            "        uint32_t value = shared_region.sensor_value;\n"
            "        uint32_t seq   = shared_region.sequence;\n",
            "        shared_region.flag = 0;\n"
            "        uint32_t value = shared_region.sensor_value;\n"
            "        uint32_t seq   = shared_region.sequence;\n",
            1,
        ).replace(
            "        /* Acknowledge consumption: clear flag so producer can write again */\n"
            "        shared_region.flag = 0;\n",
            "",
            1,
        ),
        "must_fail": ["consumer_releases_after_read"],
    },
    {
        "name": "consumer_ignores_flag",
        "description": "consumer reads on a timer without checking the flag",
        "mutation": lambda code: code.replace(
            "        if (shared_region.flag == 0) {\n            k_yield();\n            continue;\n        }\n",
            "        k_msleep(PRODUCE_INTERVAL_MS);\n",
            1,
        ),
        "must_fail": ["consumer_reads_only_when_flagged"],
    },
]
