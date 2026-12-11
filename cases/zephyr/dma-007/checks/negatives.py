"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Guards the 2026-12-07 relaxations: dma_config/dma_start are counted by call
flow (a per-channel helper called twice counts twice), and channel_priority
values are resolved through #define and helper-parameter call sites.
"""


def _replace_all(code: str, *pairs: tuple[str, str]) -> str:
    """Apply every (old, new) replacement once, or none if any ``old`` is missing.

    Keeps the mutation a no-op on code that lacks the reference's text, so L4
    does not report a "missed" mutation that never seeded the bug.
    """
    if any(old not in code for old, _new in pairs):
        return code
    for old, new in pairs:
        code = code.replace(old, new, 1)
    return code


NEGATIVES = [
    {
        "name": "same_priority_via_define",
        "description": "both channels get priority 0; the low one spells it with a #define",
        "mutation": lambda code: code.replace(
            "#define BUF_SIZE 32\n", "#define BUF_SIZE 32\n#define PRIO_LOW 0\n"
        ).replace("\t\t.channel_priority  = 1,", "\t\t.channel_priority  = PRIO_LOW,"),
        "must_fail": ["different_priority_values"],
    },
    {
        "name": "only_one_channel_configured",
        "description": "the low-priority channel is started without ever being configured",
        "mutation": lambda code: code.replace(
            "\tret = dma_config(dma_dev, CH_LOW, &cfg_lo);\n", "\tret = 0;\n"
        ),
        "must_fail": ["two_dma_config_calls"],
    },
    {
        "name": "only_one_channel_started",
        "description": "the low-priority channel is configured but never started",
        "mutation": lambda code: code.replace(
            "\tret = dma_start(dma_dev, CH_LOW);\n\tif (ret < 0) {\n"
            "\t\tprintk(\"DMA start CH_LOW failed: %d\\n\", ret);\n"
            "\t\tdma_stop(dma_dev, CH_HIGH);\n\t\treturn ret;\n\t}\n",
            "",
        ),
        "must_fail": ["two_dma_start_calls"],
    },
    # --- Safety rules (2026-12-09 hardening) ---
    {
        "name": "low_config_not_validated",
        "description": "the low-priority channel's dma_config() result is ignored",
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("DMA config CH_LOW failed: %d\\n", ret);\n'
            '\t\treturn ret;\n\t}\n',
            "",
            1,
        ),
        "must_fail": ["both_configs_validated"],
    },
    {
        "name": "shared_completion_signal",
        "description": "the low-priority callback gives the high channel's semaphore",
        "mutation": lambda code: code.replace(
            '\tprintk("Low priority channel done (status %d)\\n", status);\n\tk_sem_give(&sem_lo);',
            '\tprintk("Low priority channel done (status %d)\\n", status);\n\tk_sem_give(&sem_hi);',
            1,
        ),
        "must_fail": ["separate_completion_signals"],
    },
    {
        "name": "wait_only_high",
        "description": "main never waits for the low-priority channel",
        "mutation": lambda code: code.replace(
            "\tret = k_sem_take(&sem_lo, K_SECONDS(1));\n\tif (ret < 0) {\n"
            "\t\tprintk(\"Low priority channel timed out\\n\");\n"
            "\t\tdma_stop(dma_dev, CH_LOW);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["waits_for_both_channels"],
    },
    {
        "name": "verify_only_high",
        "description": "the low-priority destination is never compared",
        "mutation": lambda code: code.replace(
            "if (memcmp(src_hi, dst_hi, BUF_SIZE) == 0 &&\n\t    memcmp(src_lo, dst_lo, BUF_SIZE) == 0) {",
            "if (memcmp(src_hi, dst_hi, BUF_SIZE) == 0) {",
            1,
        ),
        "must_fail": ["verifies_both_destinations"],
    },
    {
        "name": "same_priority_via_context_member",
        "description": "priorities come from per-channel context structs whose "
        "designated initialisers give both channels 0U",
        "mutation": lambda code: _replace_all(
            code,
            (
                "#define BUF_SIZE 32\n",
                "#define BUF_SIZE 32\n\nstruct chan_prio {\n\tuint32_t prio;\n};\n"
                "static const struct chan_prio hi_ctx = { .prio = 0U };\n"
                "static const struct chan_prio lo_ctx = { .prio = 0U };\n",
            ),
            ("\t\t.channel_priority  = 0,", "\t\t.channel_priority  = hi_ctx.prio,"),
            ("\t\t.channel_priority  = 1,", "\t\t.channel_priority  = lo_ctx.prio,"),
        ),
        "must_fail": ["different_priority_values"],
    },
    {
        "name": "single_completion_wait",
        "description": "only the high channel's completion is awaited (one wait site)",
        "mutation": lambda code: code.replace(
            "\tret = k_sem_take(&sem_lo, K_SECONDS(1));\n\tif (ret < 0) {\n"
            "\t\tprintk(\"Low priority channel timed out\\n\");\n"
            "\t\tdma_stop(dma_dev, CH_LOW);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["completion_sync_for_both_channels"],
    },
]
