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


def _no_barrier(code: str) -> str:
    """Every fence removed (include line kept): nothing orders data vs flag."""
    return code.replace("        barrier_dmem_fence_full();\n", "").replace(
        "    barrier_dmem_fence_full();\n", ""
    )


_FLAG_HELPERS = (
    "static inline int flag_get(void)\n{\n    return shared_region.flag;\n}\n\n"
    "static inline void flag_put(int v)\n{\n    shared_region.flag = v;\n}\n\n"
    "static void producer_thread("
)


def _with_flag_helpers(code: str) -> str:
    """The flag is read and written only through one-line accessors."""
    return (
        code.replace("static void producer_thread(", _FLAG_HELPERS, 1)
        .replace("while (shared_region.flag != 0)", "while (flag_get() != 0)", 1)
        .replace("if (shared_region.flag == 0)", "if (flag_get() == 0)", 1)
        .replace("        shared_region.flag = 1;\n", "        flag_put(1);\n", 1)
        .replace("        shared_region.flag = 0;\n", "        flag_put(0);\n", 1)
    )


NEGATIVES += [
    {
        "name": "no_memory_barrier",
        "description": "every fence is removed; only the barrier.h include line remains",
        "mutation": _no_barrier,
        "must_fail": ["memory_barrier_present"],
    },
    {
        "name": "relaxed_atomics_only",
        "description": "fences replaced by relaxed __atomic stores of the flag, which "
        "order nothing",
        "mutation": lambda code: _no_barrier(code)
        .replace(
            "        shared_region.flag = 1;\n",
            "        __atomic_store_n(&shared_region.flag, 1, __ATOMIC_RELAXED);\n",
            1,
        )
        .replace(
            "        shared_region.flag = 0;\n",
            "        __atomic_store_n(&shared_region.flag, 0, __ATOMIC_RELAXED);\n",
            1,
        ),
        "must_fail": ["memory_barrier_present"],
    },
    {
        "name": "wrapped_flag_set_before_data",
        "description": "with one-line flag accessors, the producer publishes the flag "
        "before writing the payload",
        "mutation": lambda code: _with_flag_helpers(
            code.replace(
                _DATA,
                "        shared_region.flag = 1;\n"
                "        barrier_dmem_fence_full();\n"
                "        shared_region.sensor_value = 100u + i * 10u;\n"
                "        shared_region.sequence = i;\n",
                1,
            )
        ),
        "must_fail": ["data_before_flag"],
    },
    {
        "name": "wrapped_producer_ignores_handshake",
        "description": "with one-line flag accessors, the producer overwrites the slot "
        "without waiting for the consumer",
        "mutation": lambda code: _with_flag_helpers(code).replace(
            "        while (flag_get() != 0) {\n            k_yield();\n        }\n", "", 1
        ),
        "must_fail": ["producer_waits_for_free_slot"],
    },
    {
        "name": "wrapped_consumer_ignores_flag",
        "description": "with one-line flag accessors, the consumer reads on a timer "
        "without checking the flag",
        "mutation": lambda code: _with_flag_helpers(code).replace(
            "        if (flag_get() == 0) {\n            k_yield();\n            continue;\n        }\n",
            "        k_msleep(PRODUCE_INTERVAL_MS);\n",
            1,
        ),
        "must_fail": ["consumer_reads_only_when_flagged"],
    },
]
