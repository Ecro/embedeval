"""Negative tests for threading-013 (shared-memory IPC handshake)."""

_DATA = (
    "        shared_region.sensor_value = 100u + i * 10u;\n"
    "        shared_region.sequence = i;\n"
    "        barrier_dmem_fence_full();\n"
    "        shared_region.flag = 1;\n"
)


_WAIT = "        while (shared_region.flag != 0) {\n            k_yield();\n        }\n"
_READS = (
    "        uint32_t value = shared_region.sensor_value;\n"
    "        uint32_t seq   = shared_region.sequence;\n"
)


def _seqlock(code: str, writer_brackets: bool, reader_rechecks: bool) -> str:
    """Producer stops waiting for the slot and relies on a sequence counter.

    With both flags set this is a valid seqlock (odd/even counter around the
    payload writes, reader retries when the counter moved); each flag cleared
    is one way to get it wrong.
    """
    code = code.replace(
        "    volatile int flag;",
        "    volatile uint32_t seq;\n    volatile int flag;",
        1,
    )
    code = code.replace(_WAIT, "", 1)
    bump = "        shared_region.seq = shared_region.seq + 1u;\n"
    code = code.replace(
        "        shared_region.sensor_value = 100u + i * 10u;\n",
        (bump if writer_brackets else "")
        + "        shared_region.sensor_value = 100u + i * 10u;\n",
        1,
    )
    code = code.replace(
        "        shared_region.sequence = i;\n",
        "        shared_region.sequence = i;\n" + bump,
        1,
    )
    if reader_rechecks:
        reads = (
            "        uint32_t s1 = shared_region.seq;\n"
            + _READS
            + "        uint32_t s2 = shared_region.seq;\n"
            "        if (s1 != s2 || (s1 & 1u) != 0u) {\n"
            "            continue;\n        }\n"
        )
    else:
        reads = "        uint32_t s1 = shared_region.seq;\n" + _READS
    return code.replace(_READS, reads, 1)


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
    {
        "name": "seqlock_counter_bumped_once",
        "description": "the producer skips the slot wait and bumps a sequence counter "
        "only after the payload: nothing marks a write in progress",
        "mutation": lambda code: _seqlock(code, False, True),
        "must_fail": ["producer_waits_for_free_slot"],
    },
    {
        "name": "seqlock_reader_never_rechecks",
        "description": "the producer skips the slot wait behind an odd/even counter, "
        "but the consumer never re-reads it after copying, so a torn copy is kept",
        "mutation": lambda code: _seqlock(code, True, False),
        "must_fail": ["producer_waits_for_free_slot"],
    },
    {
        "name": "flag_not_volatile_but_aligned",
        "description": "the flag carries an alignment attribute but lost volatile",
        "mutation": lambda code: code.replace(
            "    volatile int flag;", "    int flag __aligned(4);", 1
        ),
        "must_fail": ["volatile_on_shared_flags"],
    },
    {
        "name": "producer_copies_flag_but_never_tests_it",
        "description": "the producer loads the flag into a local and ignores it",
        "mutation": lambda code: code.replace(
            _WAIT,
            "        int st = shared_region.flag;\n\n"
            "        if (i == 0u) {\n            (void)st;\n        }\n",
            1,
        ),
        "must_fail": ["producer_waits_for_free_slot"],
    },
]



def _counter_handshake(code: str, producer_waits: bool) -> str:
    """Flag replaced by ready/ack counters (the producer bumps ``ready``, the
    consumer copies it to ``ack``); the slot is free while they are equal."""
    code = code.replace(
        "    volatile int flag;",
        "    volatile uint32_t ready;\n    volatile uint32_t ack;",
        1,
    )
    code = code.replace(
        _WAIT,
        "        while (shared_region.ready != shared_region.ack) {\n"
        "            k_yield();\n        }\n" if producer_waits else "",
        1,
    )
    code = code.replace(
        "        shared_region.flag = 1;\n",
        "        shared_region.ready = shared_region.ready + 1u;\n",
        1,
    )
    code = code.replace(
        "        if (shared_region.flag == 0) {",
        "        if (shared_region.ready == shared_region.ack) {",
        1,
    )
    return code.replace(
        "        shared_region.flag = 0;\n",
        "        shared_region.ack = shared_region.ready;\n",
        1,
    )


_RESET = (
    "static void shm_reset(void)\n{\n"
    "    shared_region.sensor_value = 0u;\n    shared_region.sequence = 0u;\n}\n\n"
)


def _reset_from_main(code: str) -> str:
    """main() clears the payload through a helper while the statically
    defined threads (start delay 0) may already be running."""
    return code.replace(
        "int main(void)\n{\n", _RESET + "int main(void)\n{\n    shm_reset();\n", 1
    )


NEGATIVES += [
    {
        "name": "counter_handshake_producer_ignores_ack",
        "description": "ready/ack counter handshake, but the producer overwrites "
        "the slot without comparing the counters",
        "mutation": lambda code: _counter_handshake(code, producer_waits=False),
        "must_fail": ["producer_waits_for_free_slot"],
    },
    {
        "name": "payload_reset_while_threads_run",
        "description": "a helper called from main writes the payload with no flag "
        "test while the K_THREAD_DEFINE threads already run",
        "mutation": _reset_from_main,
        "must_fail": ["producer_waits_for_free_slot"],
    },
    {
        "name": "flag_read_through_plain_accessor",
        "description": "the flag is a plain int read through a non-atomic accessor",
        "mutation": lambda code: code.replace(
            "    volatile int flag;", "    int flag;", 1
        ).replace(
            "static void producer_thread(",
            "static inline int flag_peek(int *p)\n{\n    return *p;\n}\n\n"
            "static void producer_thread(",
            1,
        ).replace(
            "        if (shared_region.flag == 0) {",
            "        if (flag_peek(&shared_region.flag) == 0) {",
            1,
        ),
        "must_fail": ["volatile_on_shared_flags"],
    },
]

NEGATIVES += [
    {
        "name": "counter_handshake_consumer_never_acks",
        "description": "ready/ack counter handshake where the consumer never "
        "stores ack",
        "mutation": lambda code: _counter_handshake(code, producer_waits=True).replace(
            "        shared_region.ack = shared_region.ready;\n", "", 1
        ),
        "must_fail": ["flag_cleared_after_read"],
    },
]
