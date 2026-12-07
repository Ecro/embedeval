"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Guards the 2026-12-07 relaxations: dma_config/dma_start are counted by call
flow (a per-channel helper called twice counts twice), and channel_priority
values are resolved through #define and helper-parameter call sites.
"""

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
        "mutation": lambda code: code.replace("\tdma_start(dma_dev, CH_LOW);\n", ""),
        "must_fail": ["two_dma_start_calls"],
    },
]
