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
            "    k_sem_give(&data_ready_sem);\n",
            "    k_mutex_unlock(&data_ready_mtx);\n",
        ),
        "must_fail": ["isr_signals_via_semaphore"],
    },
    {
        "name": "printk_in_callback",
        "description": "the interrupt callback prints each sample itself",
        "mutation": lambda code: code.replace(
            "        head = next_head;\n",
            '        head = next_head;\n        printk("sample %u\\n", sample);\n',
        ),
        "must_fail": ["no_forbidden_apis_in_isr"],
    },
    {
        "name": "callback_called_directly",
        "description": "main() calls the GPIO callback itself; no interrupt is configured",
        "mutation": lambda code: (
            code.replace(
                "    ret = gpio_add_callback(gpio_dev, &drdy_cb);", "    ret = 0;"
            )
            .replace(
                "    ret = gpio_pin_interrupt_configure(gpio_dev, DRDY_PIN, GPIO_INT_EDGE_RISING);",
                "    ret = 0;",
            )
            .replace(
                "        gpio_emul_input_set(gpio_dev, DRDY_PIN, 1);\n",
                "        adc_data_ready_callback(gpio_dev, &drdy_cb, BIT(DRDY_PIN));\n",
            )
        ),
        "must_fail": ["interrupt_source_configured"],
    },
    {
        "name": "stack_protection_only_in_comments",
        "description": "stack protection exists only as comments and a log string; "
        "the thread is created with a bare size constant",
        "mutation": lambda code: code.replace(
            "K_THREAD_STACK_SIZEOF(proc_stack),", "PROC_STACK_SIZE,"
        ).replace(
            "    if (k_thread_stack_space_get(k_current_get(), &unused) == 0) {",
            "    if (0) {",
        ),
        "must_fail": ["stack_overflow_protection_configured"],
    },
    {
        "name": "thread_sleeps_not_waits",
        "description": "the processing thread sleeps 100 ms instead of waiting on the semaphore",
        "mutation": lambda code: code.replace(
            "        k_sem_take(&data_ready_sem, K_FOREVER);\n",
            "        k_msleep(100);\n",
            1,
        ),
        "must_fail": ["thread_waits_on_isr_semaphore"],
    },
    {
        "name": "thread_polls_semaphore",
        "description": "the processing thread polls the semaphore with K_NO_WAIT",
        "mutation": lambda code: code.replace(
            "        k_sem_take(&data_ready_sem, K_FOREVER);\n",
            "        (void)k_sem_take(&data_ready_sem, K_NO_WAIT);\n",
            1,
        ),
        "must_fail": ["thread_waits_on_isr_semaphore"],
    },
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "tiny_stack",
        "description": "processing thread stack cut to 128 bytes while it calls printk",
        "mutation": lambda code: code.replace(
            "#define PROC_STACK_SIZE  1024", "#define PROC_STACK_SIZE  128", 1
        ),
        "must_fail": ["printing_thread_stack_not_tiny"],
    },
    {
        "name": "handler_member_called_from_main",
        "description": "main() dispatches through drdy_cb.handler itself; no "
        "interrupt is configured (the check follows cb.handler() only from a "
        "timer/irq_offload handler)",
        "mutation": lambda code: (
            code.replace(
                "    ret = gpio_add_callback(gpio_dev, &drdy_cb);", "    ret = 0;"
            )
            .replace(
                "    ret = gpio_pin_interrupt_configure(gpio_dev, DRDY_PIN, "
                "GPIO_INT_EDGE_RISING);",
                "    ret = 0;",
            )
            .replace(
                "        gpio_emul_input_set(gpio_dev, DRDY_PIN, 1);\n",
                "        drdy_cb.handler(gpio_dev, &drdy_cb, BIT(DRDY_PIN));\n",
            )
        ),
        "must_fail": ["interrupt_source_configured"],
    },
]
