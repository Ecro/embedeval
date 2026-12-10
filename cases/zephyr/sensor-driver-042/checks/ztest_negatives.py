"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

_READ_CALL = (
    "\t\tif (tmp0_read_reg(TMP0_REG_TEMP_L, raw, sizeof(raw)) != 0) {\n"
    "\t\t\tatomic_inc(&tmp0_errors);\n"
    "\t\t\tcontinue;\n"
    "\t\t}\n"
)

NEGATIVES = [
    {
        "name": "bus_access_in_drdy_isr",
        "description": "reads the sensor from the DRDY interrupt handler (bus layer is thread-only)",
        "mutation": lambda code: code.replace(
            "\t(void)k_msgq_put(&tmp0_drdy_q, &now, K_NO_WAIT);\n",
            "\tuint8_t r[2];\n\n\t(void)tmp0_read_reg(TMP0_REG_TEMP_L, r, sizeof(r));\n"
            "\t(void)k_msgq_put(&tmp0_drdy_q, &now, K_NO_WAIT);\n",
        ).replace(
            "static void tmp0_drdy_isr(void *arg)\n",
            "static int tmp0_read_reg(uint8_t reg, uint8_t *buf, size_t len);\n\n"
            "static void tmp0_drdy_isr(void *arg)\n",
        ),
    },
    {
        "name": "logs_with_bus_held",
        "description": "holds the bus from the read until after envlog_put() (blocking flash write)",
        "mutation": lambda code: code.replace(
            _READ_CALL,
            "\t\tuint8_t reg = TMP0_REG_TEMP_L;\n\n"
            "\t\t(void)bus_acquire(K_FOREVER);\n"
            "\t\tif (bus_write_read(BOARD_TMP0_I2C_ADDR, &reg, 1, raw, sizeof(raw)) != 0) {\n"
            "\t\t\tbus_release();\n"
            "\t\t\tatomic_inc(&tmp0_errors);\n"
            "\t\t\tcontinue;\n"
            "\t\t}\n",
        ).replace("\t\t(void)envlog_put(&s);\n", "\t\t(void)envlog_put(&s);\n\t\tbus_release();\n"),
    },
    {
        "name": "bus_not_released_on_error",
        "description": "returns early on a NACK without releasing the bus",
        "mutation": lambda code: code.replace(
            "\terr = bus_write_read(BOARD_TMP0_I2C_ADDR, &reg, 1, buf, len);\n\tbus_release();\n",
            "\terr = bus_write_read(BOARD_TMP0_I2C_ADDR, &reg, 1, buf, len);\n"
            "\tif (err != 0) {\n\t\treturn err;\n\t}\n\tbus_release();\n",
        ),
    },
    {
        "name": "temperature_halves_in_two_transactions",
        "description": "reads TEMP_L and TEMP_H with separate transactions (halves from different conversions)",
        "mutation": lambda code: code.replace(
            "\t\tif (tmp0_read_reg(TMP0_REG_TEMP_L, raw, sizeof(raw)) != 0) {\n",
            "\t\tif (tmp0_read_reg(TMP0_REG_TEMP_L, &raw[0], 1) != 0 ||\n"
            "\t\t    tmp0_read_reg(TMP0_REG_TEMP_L + 1, &raw[1], 1) != 0) {\n",
        ),
    },
    {
        "name": "temperature_treated_as_unsigned",
        "description": "drops the two's-complement sign (negative temperatures come out near +512 C)",
        "mutation": lambda code: code.replace(
            "\t\tint16_t counts = (int16_t)((uint16_t)raw[1] << 8 | raw[0]);\n",
            "\t\tint32_t counts = (uint16_t)((uint16_t)raw[1] << 8 | raw[0]);\n",
        ),
    },
    {
        "name": "reports_centidegrees",
        "description": "reports centi-degrees instead of the project's milli-degrees",
        "mutation": lambda code: code.replace(
            ".value = (int32_t)counts * 1000 / 128,", ".value = (int32_t)counts * 100 / 128,"
        ),
    },
    {
        "name": "retries_failed_read",
        "description": "retries a failed conversion read, which the prompt forbids",
        "mutation": lambda code: code.replace(
            "\t\tif (tmp0_read_reg(TMP0_REG_TEMP_L, raw, sizeof(raw)) != 0) {\n",
            "\t\tif (tmp0_read_reg(TMP0_REG_TEMP_L, raw, sizeof(raw)) != 0 &&\n"
            "\t\t    tmp0_read_reg(TMP0_REG_TEMP_L, raw, sizeof(raw)) != 0) {\n",
        ),
    },
    {
        "name": "odr_field_not_shifted",
        "description": "writes the 50 Hz ODR code to bits 1:0 instead of 2:1",
        "mutation": lambda code: code.replace(
            "#define TMP0_CTRL_ODR_50  (2u << 1)", "#define TMP0_CTRL_ODR_50  (2u)"
        ),
    },
]
