"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_RELOAD = (
    "\tdma_reload(dev, channel,\n"
    "\t\t   (uint32_t)src_buf,\n"
    "\t\t   (uint32_t)ping_pong[next],\n"
    "\t\t   BUF_SIZE);\n"
)
_WAIT = "\t\tret = k_sem_take(&dma_sem, K_SECONDS(1));\n"

NEGATIVES = [
    {
        "name": "reload_moved_to_main_loop",
        "description": (
            "the callback only signals; main reloads after k_sem_take, so the"
            " next buffer is armed late (outside the completion callback)"
        ),
        "mutation": lambda code: code.replace(_RELOAD, "").replace(
            _WAIT,
            _WAIT + "\t\tdma_reload(dma_dev_ptr, DMA_CHANNEL, (uint32_t)src_buf,"
            " (uint32_t)ping_pong[current_buf], BUF_SIZE);\n",
        ),
        "must_fail": ["reload_in_callback"],
    },
    {
        "name": "reload_only_in_log_string",
        "description": "the callback mentions dma_reload only inside a printk string",
        "mutation": lambda code: code.replace(
            _RELOAD, "\tprintk(\"dma_reload skipped\\n\");\n"
        ),
        "must_fail": ["reload_in_callback"],
    },
    # --- Safety rules (2026-12-09 hardening) ---
    {
        "name": "no_ready_check",
        "description": "device_is_ready() check removed; the DMA is used unchecked",
        "mutation": lambda code: code.replace(
            '\tif (!device_is_ready(dma_dev_ptr)) {\n\t\tprintk("DMA device not ready\\n");\n'
            '\t\treturn -ENODEV;\n\t}\n\n',
            "",
            1,
        ),
        "must_fail": ["device_ready_before_use"],
    },
    {
        "name": "active_not_tracked",
        "description": "the active-buffer index is never updated, so every reload targets the same buffer",
        "mutation": lambda code: code.replace("\tcurrent_buf = next;\n", "", 1),
        "must_fail": ["callback_tracks_active_buffer"],
    },
    {
        "name": "reload_same_buffer",
        "description": "reload re-targets the buffer that just completed instead of the next one",
        "mutation": lambda code: code.replace(
            "(uint32_t)ping_pong[next],", "(uint32_t)ping_pong[current_buf],", 1
        ),
        "must_fail": ["reload_targets_next_buffer"],
    },
    {
        "name": "no_signal",
        "description": "the callback no longer signals the main thread",
        "mutation": lambda code: code.replace(
            "\tcurrent_buf = next;\n\tk_sem_give(&dma_sem);\n", "\tcurrent_buf = next;\n", 1
        ),
        "must_fail": ["callback_signals_main_thread"],
    },
    {
        "name": "no_final_stop",
        "description": "final dma_stop removed; the circular DMA keeps running (stop only on timeout)",
        "mutation": lambda code: code.replace(
            '\tdma_stop(dma_dev_ptr, DMA_CHANNEL);\n\tprintk("Circular', '\tprintk("Circular', 1
        ),
        "must_fail": ["dma_stopped_after_transfers"],
    },
    {
        "name": "reload_flips_back_with_suffixed_xor",
        "description": "next = current_buf ^ 1U, then the reload targets next ^ 1U: "
        "two flips, so the DMA re-fills the buffer that just completed",
        "mutation": lambda code: code.replace(
            "\tint next = (current_buf + 1) % 2;\n", "\tint next = current_buf ^ 1U;\n", 1
        ).replace("(uint32_t)ping_pong[next],", "(uint32_t)ping_pong[next ^ 1U],", 1),
        "must_fail": ["reload_targets_next_buffer"],
    },
    {
        "name": "cyclic_cleared",
        "description": "cyclic = 0, no reload_en bits: the DMA stops after one block",
        "mutation": lambda code: code.replace(
            "\t\t.cyclic = 1,\n", "\t\t.cyclic = 0,\n", 1
        ),
        "must_fail": ["cyclic_enabled"],
    },
    {
        "name": "cyclic_only_in_comment",
        "description": "the cyclic bit is only mentioned in a comment",
        "mutation": lambda code: code.replace(
            "\t\t.cyclic = 1,\n", "\t\t/* .cyclic = 1, circular mode */\n", 1
        ),
        "must_fail": ["cyclic_flag_set", "cyclic_enabled"],
    },
    {
        "name": "only_source_reload_en",
        "description": "cyclic dropped; only source_reload_en = 1 (dest not reloaded)",
        "mutation": lambda code: code.replace("\t\t.cyclic = 1,\n", "", 1).replace(
            "\t\t.block_size = BUF_SIZE,\n",
            "\t\t.block_size = BUF_SIZE,\n\t\t.source_reload_en = 1,\n",
            1,
        ),
        "must_fail": ["cyclic_flag_set", "cyclic_enabled"],
    },
]
