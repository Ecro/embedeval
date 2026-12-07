"""Negative tests for the USART kernel clock overlay (device-tree-007)."""

NEGATIVES = [
    {
        "name": "hsi_not_enabled",
        "description": (
            "clk_hsi left disabled — the clock driver rejects the HSI source "
            "and usart1 fails to initialise"
        ),
        "mutation": lambda code: code.replace(
            '&clk_hsi {\n    status = "okay";\n};\n', ""
        ),
        "must_fail": ["hsi_oscillator_enabled"],
    },
    {
        "name": "sysclk_selected",
        "description": "USART1_SEL(1) selects SYSCLK, not HSI16",
        "mutation": lambda code: code.replace("USART1_SEL(2)", "USART1_SEL(1)"),
        "must_fail": ["kernel_clock_hsi16"],
    },
    {
        "name": "bus_clock_dropped",
        "description": (
            "only the HSI entry — the first clocks cell is taken as the bus "
            "gate, so the register interface is never clocked"
        ),
        "mutation": lambda code: code.replace(
            "<&rcc STM32_CLOCK(APB2, 14U)>,\n             ", ""
        ),
        "must_fail": ["bus_clock_kept"],
    },
]
