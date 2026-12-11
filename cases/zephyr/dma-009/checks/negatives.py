"""Negative tests for DMA transfer abort and error recovery.

Reference: cases/dma-009/reference/main.c
Checks:    cases/dma-009/checks/behavior.py

The reference:
  - calls dma_stop(dma_dev, DMA_CHANNEL) on timeout to abort the transfer
  - calls dma_start(dma_dev, DMA_CHANNEL) at least twice:
      once in the retry loop and once for the final channel-reuse transfer

Mutation strategy
-----------------
* no_dma_stop : removes the dma_stop call entirely.
  The check dma_stop_called looks for "dma_stop" in stripped code — will fail.

* single_dma_start : removes the dma_start call inside the retry loop, leaving
  only the one-shot final transfer. dma_start_called_twice requires dma_start
  to be reachable more than once (loop, repeated helper, or two call sites) —
  will fail. (The previous mutation removed the *final* call instead, which
  left the retry loop restarting the channel correctly: it never described a
  real bug, and only failed because the check counted tokens.)
"""


def _remove_lines(code: str, pattern: str) -> str:
    return "\n".join(line for line in code.splitlines() if pattern not in line)


NEGATIVES = [
    {
        "name": "no_dma_stop",
        "description": (
            "dma_stop() never called on timeout — in-progress DMA channel is "
            "abandoned and cannot be safely reconfigured or restarted"
        ),
        "mutation": lambda code: _remove_lines(code, "dma_stop"),
        "must_fail": ["dma_stop_called"],
    },
    {
        "name": "single_dma_start",
        "description": (
            "The retry loop no longer calls dma_start(): after an abort the "
            "channel is reconfigured but never restarted, so every retry "
            "silently times out and only the one-shot final transfer starts"
        ),
        # Only the retry-loop dma_start is indented two tabs; the final
        # channel-reuse call sits outside the loop and stays.
        "mutation": lambda code: code.replace(
            "\t\tret = dma_start(dma_dev, DMA_CHANNEL);\n\t\tif (ret < 0) {",
            "\t\tret = 0;\n\t\tif (ret < 0) {",
            1,
        ),
        "must_fail": ["dma_start_called_twice"],
    },
    {
        # Configured once before the retry loop and never again after an
        # abort: the retry restarts a stopped, unconfigured channel.
        "name": "no_reconfigure_after_stop",
        "mutation": lambda code: code.replace(
            "\t\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);\n"
            "\t\tif (ret < 0) {\n\t\t\tprintk(\"DMA config failed",
            "\t\tret = 0;\n\t\tif (ret < 0) {\n\t\t\tprintk(\"DMA config failed",
            1,
        ).replace(
            "\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);\n"
            "\tif (ret < 0) {\n\t\tprintk(\"Final DMA config failed",
            "\tret = 0;\n\tif (ret < 0) {\n\t\tprintk(\"Final DMA config failed",
            1,
        ).replace(
            "\tfor (attempt = 0;",
            "\tsetup_dma_config();\n"
            "\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);\n"
            "\tfor (attempt = 0;",
            1,
        ),
        "must_fail": ["dma_config_after_stop"],
    },
    # --- Safety rules (2026-12-09 hardening) ---
    {
        "name": "no_timeout",
        "description": "the retry loop waits forever, so the timeout/abort path can never run",
        "mutation": lambda code: code.replace(
            "ret = k_sem_take(&dma_done_sem, K_MSEC(TIMEOUT_MS));\n\t\tif (ret == -EAGAIN) {",
            "ret = k_sem_take(&dma_done_sem, K_FOREVER);\n\t\tif (ret == -EAGAIN) {",
            1,
        ),
        "must_fail": ["completion_wait_bounded"],
    },
    {
        "name": "no_reconfig_on_retry",
        "description": "dma_config only on the first attempt; retries start the stale config",
        "mutation": lambda code: code.replace(
            "\t\tret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);\n\t\tif (ret < 0) {\n"
            "\t\t\tprintk(\"DMA config failed",
            "\t\tret = (attempt == 0) ? dma_config(dma_dev, DMA_CHANNEL, &dma_cfg) : 0;\n"
            "\t\tif (ret < 0) {\n\t\t\tprintk(\"DMA config failed",
            1,
        ),
        "must_fail": ["reconfigured_every_retry"],
    },
    {
        "name": "no_sem_reset",
        "description": "semaphore not reset before restart; a late callback from the aborted transfer satisfies the retry",
        "mutation": lambda code: code.replace(
            "\t\t/* Reset semaphore and start transfer */\n\t\tk_sem_reset(&dma_done_sem);\n",
            "\t\t/* Start transfer */\n",
            1,
        ),
        "must_fail": ["completion_signal_cleared_per_retry"],
    },
    {
        "name": "no_retry",
        "description": "the timeout path returns instead of retrying",
        "mutation": lambda code: code.replace(
            "\t\t\t/* Reconfigure: dma_config will be called at top of next iteration */\n"
            "\t\t\tcontinue;",
            "\t\t\treturn -ETIMEDOUT;",
            1,
        ),
        "must_fail": ["retry_after_abort"],
    },
    {
        "name": "failed_counted_as_completion",
        "description": "callback error status never tested in the retry loop; errored transfers count as completions",
        "mutation": lambda code: code.replace(
            '\t\tif (dma_callback_status != 0) {\n\t\t\tprintk("DMA callback error: %d\\n", '
            'dma_callback_status);\n\t\t\tcontinue;\n\t\t}\n',
            "",
            1,
        ),
        "must_fail": ["callback_error_not_counted_as_completion"],
    },
    {
        "name": "every_wait_forever_via_define",
        "description": "both completion waits use a #define that expands to K_FOREVER: "
        "no timeout can ever fire",
        "mutation": lambda code: code.replace(
            "#define TIMEOUT_MS     500\n",
            "#define TIMEOUT_MS     500\n#define XFER_WAIT      K_FOREVER\n",
            1,
        ).replace("K_MSEC(TIMEOUT_MS)", "XFER_WAIT")
        if "#define TIMEOUT_MS     500\n" in code
        else code,
        "must_fail": ["timeout_mechanism_present", "completion_wait_bounded"],
    },
    {
        "name": "stop_in_if_condition_then_return",
        "description": "the abort is tested inline (if (dma_stop(...) < 0)) and the "
        "path after a successful abort returns instead of retrying",
        "mutation": lambda code: code.replace(
            "\t\t\tret = dma_stop(dma_dev, DMA_CHANNEL);\n\t\t\tif (ret < 0) {",
            "\t\t\tif (dma_stop(dma_dev, DMA_CHANNEL) < 0) {",
            1,
        ).replace(
            "\t\t\t/* Reconfigure: dma_config will be called at top of next"
            " iteration */\n\t\t\tcontinue;",
            "\t\t\treturn -ETIMEDOUT;",
            1,
        ),
        "must_fail": ["retry_after_abort"],
    },
    {
        "name": "ternary_timeout_forever",
        "description": "every wait is `timeout_count ? K_FOREVER : K_MSEC(...)`: "
        "after the first timeout the thread can block forever",
        "mutation": lambda code: code.replace(
            "K_MSEC(TIMEOUT_MS));",
            "(timeout_count ? K_FOREVER : K_MSEC(TIMEOUT_MS)));",
        ),
        "must_fail": ["timeout_mechanism_present"],
    },
]
