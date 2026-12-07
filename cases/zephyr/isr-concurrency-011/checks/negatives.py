"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Guards the 2026-12-07 rewrite: the ISR callback is found by registration
(gpio_init_callback/IRQ_CONNECT) or by name suffix with brace-matched bodies,
and stack protection must appear in code, not in comments or strings.
"""

NEGATIVES = [
    {
        "name": "mutex_signal_from_callback",
        "description": "the data-ready callback signals the thread by unlocking a mutex",
        "mutation": lambda code: code.replace(
            "    k_sem_give(&data_ready_sem);\n", "    k_mutex_unlock(&data_ready_mtx);\n"
        ),
        "must_fail": ["isr_signals_via_semaphore"],
    },
    {
        "name": "printk_in_callback",
        "description": "the interrupt callback prints each sample itself",
        "mutation": lambda code: code.replace(
            "        head = next_head;\n",
            "        head = next_head;\n        printk(\"sample %u\\n\", sample);\n",
        ),
        "must_fail": ["no_forbidden_apis_in_isr"],
    },
    {
        "name": "stack_protection_only_in_comments",
        "description": "stack protection exists only as comments and a log string; "
        "the thread is created with a bare size constant",
        "mutation": lambda code: code.replace(
            "K_THREAD_STACK_SIZEOF(proc_stack),", "PROC_STACK_SIZE,"
        ),
        "must_fail": ["stack_overflow_protection_configured"],
    },
]
