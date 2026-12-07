"""Negative tests for the uart0 pin control overlay (device-tree-006)."""

NEGATIVES = [
    {
        "name": "no_rx_pull_up",
        "description": "bias-pull-up dropped — RX floats when the line is idle",
        "mutation": lambda code: code.replace("            bias-pull-up;\n", ""),
        "must_fail": ["default_rx_p1_01_pull_up"],
    },
    {
        "name": "tx_rx_swapped",
        "description": "TX on P1.01 and RX on P1.02 — crossed lines",
        "mutation": lambda code: (
            code.replace("UART_TX, 1, 2", "UART_TX, 1, 9")
            .replace("UART_RX, 1, 1", "UART_RX, 1, 2")
            .replace("UART_TX, 1, 9", "UART_TX, 1, 1")
        ),
        "must_fail": ["default_tx_p1_02"],
    },
    {
        "name": "sleep_without_low_power",
        "description": "sleep state without low-power-enable — pins keep drawing",
        "mutation": lambda code: code.replace("            low-power-enable;\n", ""),
        "must_fail": ["sleep_state_same_pins_low_power"],
    },
    {
        "name": "default_state_only",
        "description": (
            'only pinctrl-names = "default" — the board\'s sleep state is left '
            "pointing at the old pins"
        ),
        "mutation": lambda code: code.replace(
            '    pinctrl-names = "default", "sleep";', '    pinctrl-names = "default";'
        ).replace("    pinctrl-1 = <&uart0_alt_sleep>;\n", ""),
        "must_fail": ["pinctrl_names_default_sleep"],
    },
]
