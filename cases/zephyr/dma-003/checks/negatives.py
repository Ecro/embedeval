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
]
