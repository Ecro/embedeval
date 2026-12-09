"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    {
        "name": "transceive_error_falls_through",
        "description": "a failed spi_transceive() is printed, then the unfilled RX buffer is compared anyway",
        "mutation": lambda code: code.replace(
            '\t\tprintk("SPI transceive failed: %d\\n", ret);\n\t\treturn ret;\n',
            '\t\tprintk("SPI transceive failed: %d\\n", ret);\n',
        ),
        "must_fail": ["transceive_error_aborts"],
    },
]
