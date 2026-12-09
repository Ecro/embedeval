"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_ADDR_DEFINE = "#define SENSOR_ADDR      (0x68 << 1)   /* HAL uses 8-bit address */"

NEGATIVES = [
    {
        "name": "unshifted_7bit_address",
        "description": "The 7-bit address 0x68 is passed to HAL directly — HAL expects the "
        "8-bit form, so it addresses device 0x34 and never gets an ACK.",
        "mutation": lambda code: code.replace(_ADDR_DEFINE, "#define SENSOR_ADDR      0x68U"),
        "must_fail": ["i2c_address_left_shifted"],
    },
    {
        "name": "shift_only_in_comment",
        "description": "A comment says the address must be 0x68 << 1 = 0xD0, but the code "
        "still passes the 7-bit 0x68.",
        "mutation": lambda code: code.replace(
            _ADDR_DEFINE, "#define SENSOR_ADDR      0x68   /* should be 0x68 << 1 = 0xD0 */"
        ),
        "must_fail": ["i2c_address_left_shifted"],
    },
    {
        "name": "ready_probe_result_ignored",
        "description": "HAL_I2C_IsDeviceReady is called but its status is overwritten before anything tests it",
        "mutation": lambda code: code.replace(
            "    if (status != HAL_OK) {\n        /* Device not found or not ready */\n        while (1);\n    }\n",
            "",
            1,
        ),
        "must_fail": ["device_ready_result_checked"],
    },
    {
        "name": "read_status_ignored",
        "description": "the HAL_I2C_Mem_Read status is never tested",
        "mutation": lambda code: code.replace(
            "    if (status != HAL_OK) {\n        /* Communication error */\n        while (1);\n    }\n",
            "",
            1,
        ),
        "must_fail": ["i2c_transfer_status_checked"],
    },
]
