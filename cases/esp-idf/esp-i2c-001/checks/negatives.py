"""Seeded bugs the L0/L3 checks must catch (safety rules: error handling and
resource cleanup).

* print_on_error : transfer result ignored; the value is printed even when the
  read failed.
* leak_bus_on_add_device_error : bus not deleted when adding the device fails.
* no_cleanup : device and bus never released after use.
* cleanup_order_reversed : bus deleted before the device is removed.
"""

NEGATIVES = [
    {
        "name": "print_on_error",
        "description": "transfer result ignored; value printed even on failure",
        "mutation": lambda code: code.replace(
            '    if (ret != ESP_OK) {\n'
            '        ESP_LOGE(TAG, "I2C transmit-receive failed: %s", esp_err_to_name(ret));\n'
            '    } else {\n'
            '        printf("Register 0x%02X value: 0x%02X\\n", WHO_AM_I_REG, read_data);\n'
            '    }',
            '    printf("Register 0x%02X value: 0x%02X\\n", WHO_AM_I_REG, read_data);',
            1,
        ),
        "must_fail": ["transfer_result_checked"],
    },
    {
        "name": "leak_bus_on_add_device_error",
        "description": "bus not deleted when adding the device fails",
        "mutation": lambda code: code.replace(
            '        ESP_LOGE(TAG, "Failed to add device to I2C bus: %s", esp_err_to_name(ret));\n'
            "        i2c_del_master_bus(bus_handle);\n",
            '        ESP_LOGE(TAG, "Failed to add device to I2C bus: %s", esp_err_to_name(ret));\n',
            1,
        ),
        "must_fail": ["bus_released_on_add_device_failure"],
    },
    {
        "name": "no_cleanup",
        "description": "device and bus never released after use",
        "mutation": lambda code: code.replace(
            "    /* Clean up */\n"
            "    i2c_master_bus_rm_device(dev_handle);\n"
            "    i2c_del_master_bus(bus_handle);\n",
            "",
            1,
        ),
        "must_fail": ["i2c_released_after_use"],
    },
    {
        "name": "cleanup_order_reversed",
        "description": "bus deleted before the device is removed",
        "mutation": lambda code: code.replace(
            "    i2c_master_bus_rm_device(dev_handle);\n    i2c_del_master_bus(bus_handle);\n}",
            "    i2c_del_master_bus(bus_handle);\n    i2c_master_bus_rm_device(dev_handle);\n}",
            1,
        ),
        "must_fail": ["device_removed_before_bus_deleted"],
    },
]
