"""Negative tests for isr-concurrency-006 (ISR-safe FIFO with k_fifo)."""

NEGATIVES = [
    {
        # The bug the check exists for: a blocking get from interrupt context.
        "name": "blocking_get_in_isr",
        "mutation": lambda code: code.replace(
            "\t/* k_fifo_put is ISR-safe and non-blocking */",
            "\t(void)k_fifo_get(&my_fifo, K_FOREVER);\n"
            "\t/* k_fifo_put is ISR-safe and non-blocking */",
            1,
        ),
        "must_fail": ["k_fifo_get_not_in_isr"],
    },
    {
        "name": "timed_get_in_isr",
        "mutation": lambda code: code.replace(
            "\t/* k_fifo_put is ISR-safe and non-blocking */",
            "\t(void)k_fifo_get(&my_fifo, K_MSEC(10));\n"
            "\t/* k_fifo_put is ISR-safe and non-blocking */",
            1,
        ),
        "must_fail": ["k_fifo_get_not_in_isr"],
    },
    {
        "name": "reserved_not_first",
        "description": "payload placed before the reserved word; k_fifo_put overwrites the value",
        "mutation": lambda code: code.replace(
            "\tvoid *fifo_reserved;\n\tuint32_t value;\n",
            "\tuint32_t value;\n\tvoid *fifo_reserved;\n",
            1,
        ),
        "must_fail": ["fifo_reserved_field"],
    },
    {
        "name": "single_static_item",
        "description": "one static item instead of a pool: the ISR reuses an item "
        "that may still be queued (pool check now also accepts a k_mem_slab)",
        "mutation": lambda code: code.replace(
            "static struct data_item item_pool[POOL_SIZE];",
            "static struct data_item item_pool;",
            1,
        ),
        "must_fail": ["static_item_pool"],
    },
]
