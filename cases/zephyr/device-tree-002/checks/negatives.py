"""Negative tests for the SPI NOR flash overlay (device-tree-002)."""

NEGATIVES = [
    {
        "name": "size_in_bytes",
        "description": (
            "size = <0x100000> (1 MiB as bytes) — jedec,spi-nor's size is in "
            "bits, so the driver sees a 128 KiB part and the upper 7/8 of the "
            "flash is unreachable"
        ),
        "mutation": lambda code: code.replace("<0x800000>", "<0x100000>"),
        "must_fail": ["size_in_bits_8mbit"],
    },
    {
        "name": "bus_left_disabled",
        "description": "spi1 left disabled — the flash child is never probed",
        "mutation": lambda code: code.replace(
            '&spi1 {\n    status = "okay";\n', "&spi1 {\n"
        ),
        "must_fail": ["spi1_parent_enabled"],
    },
    {
        "name": "wrong_chip_select",
        "description": "reg = <1> — flash on chip select 1 instead of 0",
        "mutation": lambda code: code.replace("reg = <0>", "reg = <1>").replace(
            "flash@0", "flash@1"
        ),
        "must_fail": ["reg_chip_select_0"],
    },
    {
        "name": "frequency_10x",
        "description": "spi-max-frequency 10 MHz — above the 1 MHz the part allows",
        "mutation": lambda code: code.replace("<1000000>", "<10000000>"),
        "must_fail": ["spi_max_frequency_1mhz"],
    },
]
