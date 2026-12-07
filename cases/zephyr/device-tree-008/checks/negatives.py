"""Negative tests for the USART DMA overlay (device-tree-008)."""

NEGATIVES = [
    {
        "name": "requests_swapped",
        "description": (
            "TX on request 24 and RX on 25 — USART1_RX/TX request lines swapped; "
            "the transmit channel waits on the receiver's request"
        ),
        "mutation": lambda code: (
            code.replace("0 25 STM32", "0 2x STM32")
            .replace("1 24 STM32", "1 25 STM32")
            .replace("0 2x STM32", "0 24 STM32")
        ),
        "must_fail": ["tx_channel0_request25"],
    },
    {
        "name": "dmamux_disabled",
        "description": "dmamux1 left disabled — no request ever reaches the DMA",
        "mutation": lambda code: code.replace(
            '&dmamux1 {\n    status = "okay";\n};\n', ""
        ),
        "must_fail": ["dma_controllers_enabled"],
    },
    {
        "name": "names_misspelled",
        "description": 'dma-names "TX", "RX" — the driver looks up lower-case names',
        "mutation": lambda code: code.replace('"tx", "rx"', '"TX", "RX"'),
        "must_fail": ["dma_names_tx_rx"],
    },
    {
        "name": "rx_direction_wrong",
        "description": "RX entry configured memory-to-peripheral",
        "mutation": lambda code: code.replace(
            "STM32_DMA_PERIPH_RX", "STM32_DMA_PERIPH_TX"
        ),
        "must_fail": ["rx_channel1_request24"],
    },
]
