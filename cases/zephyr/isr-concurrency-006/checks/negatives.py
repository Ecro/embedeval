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
]
