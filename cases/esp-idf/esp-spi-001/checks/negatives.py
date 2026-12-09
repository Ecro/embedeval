"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_TX = "    ret = spi_device_transmit(spi, &t);\n    if (ret != ESP_OK) {"

NEGATIVES = [
    {
        "name": "transmit_result_discarded",
        "description": "spi_device_transmit is a bare statement; its esp_err_t is never looked at",
        "mutation": lambda code: code.replace(
            _TX, "    spi_device_transmit(spi, &t);\n    if (0) {"
        ),
        "must_fail": ["spi_device_transmit_error_checked"],
    },
    {
        "name": "helper_result_ignored_by_caller",
        "description": (
            "a helper returns spi_device_transmit's result, but the caller drops it"
        ),
        "mutation": lambda code: code.replace(
            _TX,
            "    send_frame(spi, &t);\n    if (0) {",
        ).replace(
            "void app_main(void)",
            "static esp_err_t send_frame(spi_device_handle_t h,"
            " spi_transaction_t *tr)\n{\n    return spi_device_transmit(h, tr);\n}\n\n"
            "void app_main(void)",
        ),
        "must_fail": ["spi_device_transmit_error_checked"],
    },
    {
        "name": "bus_init_unchecked",
        "description": "spi_bus_initialize's esp_err_t is never tested",
        "mutation": lambda code: code.replace(
            '    if (ret != ESP_OK) {\n        ESP_LOGE(TAG, "SPI bus init failed: %s", esp_err_to_name(ret));\n        return;\n    }\n',
            "",
            1,
        ),
        "must_fail": ["spi_bus_initialize_error_checked"],
    },
    {
        "name": "add_device_unchecked",
        "description": (
            "spi_bus_add_device's result is stored but never tested; only the "
            "later transmit result (same variable) is"
        ),
        "mutation": lambda code: code.replace(
            '    if (ret != ESP_OK) {\n        ESP_LOGE(TAG, "SPI add device failed: %s", esp_err_to_name(ret));\n        spi_bus_free(SPI2_HOST);\n        return;\n    }\n',
            "",
            1,
        ),
        "must_fail": ["spi_bus_add_device_error_checked", "bus_freed_when_add_device_fails"],
    },
    {
        "name": "bus_leak_on_add_error",
        "description": "the add-device failure branch returns without freeing the bus",
        "mutation": lambda code: code.replace(
            '        ESP_LOGE(TAG, "SPI add device failed: %s", esp_err_to_name(ret));\n        spi_bus_free(SPI2_HOST);\n',
            '        ESP_LOGE(TAG, "SPI add device failed: %s", esp_err_to_name(ret));\n',
            1,
        ),
        "must_fail": ["bus_freed_when_add_device_fails"],
    },
]
