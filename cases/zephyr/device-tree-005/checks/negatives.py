"""Negative tests for the multi-peripheral overlay (device-tree-005)."""

NEGATIVES = [
    {
        "name": "flash_size_in_bytes",
        "description": "size = <0x200000> — bytes; the driver sees a 256 KiB part",
        "mutation": lambda code: code.replace("<0x1000000>", "<0x200000>"),
        "must_fail": ["flash_size_16mbit_in_bits"],
    },
    {
        "name": "gpio_polarity_swapped",
        "description": "P0.05 marked active high — the app reads it inverted",
        "mutation": lambda code: code.replace(
            "<&gpio0 5 GPIO_ACTIVE_LOW>", "<&gpio0 5 GPIO_ACTIVE_HIGH>"
        ),
        "must_fail": ["ctrl_gpios_pins_and_polarity"],
    },
    {
        "name": "gpios_outside_zephyr_user",
        "description": (
            "ctrl-gpios put on a made-up node — no binding, so the property is "
            "not exposed to the application"
        ),
        "mutation": lambda code: code.replace("zephyr,user {", "app_gpios {"),
        "must_fail": ["ctrl_gpios_in_zephyr_user"],
    },
    {
        "name": "sensor_wrong_address",
        "description": "BME680 at 0x76 — the board's sensor answers at 0x77",
        "mutation": lambda code: code.replace("bme680@77", "bme680@76").replace(
            "<0x77>", "<0x76>"
        ),
        "must_fail": ["bme680_address_0x77"],
    },
    {
        "name": "i2c_bus_left_disabled",
        "description": "i2c0 not enabled — the sensor is never probed",
        "mutation": lambda code: code.replace(
            '&i2c0 {\n    status = "okay";\n', "&i2c0 {\n"
        ),
        "must_fail": ["i2c0_enabled"],
    },
]
