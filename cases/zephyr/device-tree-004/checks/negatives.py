"""Negative tests for the CAN controller + transceiver overlay (device-tree-004)."""

NEGATIVES = [
    {
        "name": "standby_polarity_inverted",
        "description": (
            "standby-gpios marked GPIO_ACTIVE_LOW — the driver drives STBY high "
            "to 'enable' the transceiver, which keeps it in standby: no bus traffic"
        ),
        "mutation": lambda code: code.replace(
            "<&gpiob 4 GPIO_ACTIVE_HIGH>", "<&gpiob 4 GPIO_ACTIVE_LOW>"
        ),
        "must_fail": ["standby_gpio_pb4_active_high"],
    },
    {
        "name": "transceiver_not_linked",
        "description": "phys removed — the controller never touches the transceiver",
        "mutation": lambda code: code.replace("    phys = <&transceiver0>;\n", ""),
        "must_fail": ["controller_phys_links_transceiver"],
    },
    {
        "name": "no_gpio_transceiver_driver",
        "description": (
            "compatible lists only microchip,mcp2562fd — no driver binds it, so "
            "the STBY pin is never driven"
        ),
        "mutation": lambda code: code.replace(', "can-transceiver-gpio"', ""),
        "must_fail": ["transceiver_has_gpio_driver"],
    },
    {
        "name": "bitrate_250k",
        "description": "bitrate 250 kbit/s instead of 125 kbit/s",
        "mutation": lambda code: code.replace("<125000>", "<250000>"),
        "must_fail": ["bitrate_125k"],
    },
    {
        "name": "sample_point_percent",
        "description": "sample-point = <87> — percent instead of per mille",
        "mutation": lambda code: code.replace("<875>", "<87>"),
        "must_fail": ["sample_point_875_permille"],
    },
    {
        "name": "enable_gpio_active_high",
        "description": (
            "PB4 given as enable-gpios GPIO_ACTIVE_HIGH: enabling drives STBY "
            "high, which puts the transceiver in standby"
        ),
        "mutation": lambda code: code.replace(
            "standby-gpios = <&gpiob 4 GPIO_ACTIVE_HIGH>",
            "enable-gpios = <&gpiob 4 GPIO_ACTIVE_HIGH>",
        ),
        "must_fail": ["standby_gpio_pb4_active_high"],
    },
]
