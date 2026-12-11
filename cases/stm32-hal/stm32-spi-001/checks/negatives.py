"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

import re


_FINAL_DEASSERT = (
    "    status = HAL_SPI_Receive(&hspi1, &rx_data, 1, HAL_MAX_DELAY);\n"
    "    SPI_CS_Deassert();\n"
)
_CLK = "    __HAL_RCC_SPI1_CLK_ENABLE();\n\n"
_INIT = "    HAL_SPI_Init(&hspi1);\n"

NEGATIVES = [
    {
        "name": "cs_left_low_after_receive",
        "description": "CS is raised only on the error path; the successful transfer leaves it low",
        "mutation": lambda code: code.replace(
            _FINAL_DEASSERT,
            "    status = HAL_SPI_Receive(&hspi1, &rx_data, 1, HAL_MAX_DELAY);\n",
        ),
        "must_fail": ["cs_deasserted_after_transfer"],
    },
    {
        "name": "cs_high_only_at_init",
        "description": "CS is set high once in MX_GPIO_Init and never after a transfer",
        "mutation": lambda code: code.replace("    SPI_CS_Deassert();\n", ""),
        "must_fail": ["cs_deasserted_after_transfer"],
    },
    {
        "name": "spi_clock_never_enabled",
        "description": "the SPI1 peripheral clock is never enabled",
        "mutation": lambda code: code.replace(_CLK, ""),
        "must_fail": ["spi_clock_before_init"],
    },
    {
        "name": "spi_clock_after_init_behind_reset",
        "description": (
            "SPI1 is reset before init but its clock is enabled only after "
            "HAL_SPI_Init (FORCE_RESET must not count as the clock enable)"
        ),
        "mutation": lambda code: code.replace(
            _CLK,
            "    __HAL_RCC_SPI1_FORCE_RESET();\n    __HAL_RCC_SPI1_RELEASE_RESET();\n\n",
        ).replace(_INIT, _INIT + "    __HAL_RCC_SPI1_CLK_ENABLE();\n"),
        "must_fail": ["spi_clock_before_init"],
    },
    {
        "name": "cs_never_asserted",
        "description": "the transfer runs without CS ever being driven low (the assert helper exists but is not called)",
        "mutation": lambda code: code.replace(
            "    SPI_CS_Assert();\n\n    status = HAL_SPI_Transmit", "    status = HAL_SPI_Transmit", 1
        ),
        "must_fail": ["cs_asserted_before_transfer"],
    },
    {
        "name": "cs_left_low_on_tx_error",
        "description": "the transmit-error path stops without raising CS",
        "mutation": lambda code: code.replace(
            "    if (status != HAL_OK) {\n        SPI_CS_Deassert();\n        /* Handle error */",
            "    if (status != HAL_OK) {\n        /* Handle error */",
            1,
        ),
        "must_fail": ["cs_released_on_error_path"],
    },
    {
        "name": "cs_released_between_write_and_read",
        "description": "CS is raised after the command byte, so the response is read outside the transaction",
        "mutation": lambda code: code.replace(
            "        while (1);\n    }\n\n    status = HAL_SPI_Receive",
            "        while (1);\n    }\n    SPI_CS_Deassert();\n\n    status = HAL_SPI_Receive",
            1,
        ),
        "must_fail": ["cs_held_between_write_and_read"],
    },
    {
        "name": "tx_status_ignored",
        "description": "the transmit status is overwritten by the receive before anything tests it",
        "mutation": lambda code: code.replace(
            "    if (status != HAL_OK) {\n        SPI_CS_Deassert();\n        /* Handle error */\n        while (1);\n    }\n",
            "",
            1,
        ),
        "must_fail": ["spi_transfer_status_checked"],
    },
    {
        "name": "rx_status_ignored",
        "description": "the receive status is never tested",
        "mutation": lambda code: code.replace(
            "    SPI_CS_Deassert();\n\n    if (status != HAL_OK) {\n        /* Handle error */\n        while (1);\n    }\n",
            "    SPI_CS_Deassert();\n",
            1,
        ),
        "must_fail": ["spi_transfer_status_checked"],
    },
    {
        "name": "cs_idle_low",
        "description": "CS is configured as an output without being driven high first, so it idles asserted",
        "mutation": lambda code: code.replace(
            "    HAL_GPIO_WritePin(SPI_CS_PORT, SPI_CS_PIN, GPIO_PIN_SET);\n    GPIO_InitStruct.Pin   = SPI_CS_PIN;",
            "    GPIO_InitStruct.Pin   = SPI_CS_PIN;",
            1,
        ),
        "must_fail": ["cs_idle_high_before_first_assert"],
    },
    {
        "name": "nss_hard_input",
        "description": "NSS input mode: the master mode-faults when the unmuxed NSS input reads low.",
        "mutation": lambda code: code.replace("SPI_NSS_SOFT;", "SPI_NSS_HARD_INPUT;", 1),
        "must_fail": ["software_nss_used"],
    },
    {
        "name": "nss_left_unset",
        "description": "Init.NSS never set: the zero value is SPI_NSS_HARD_INPUT.",
        "mutation": lambda code: re.sub(r"\n[^\n]*\.Init\.NSS\s*=[^\n]*", "", code, count=1),
        "must_fail": ["software_nss_used"],
    },
]

_RX_CHECK = (
    "    SPI_CS_Deassert();\n\n    if (status != HAL_OK) {\n"
    "        /* Handle error */\n        while (1);\n    }\n"
)

NEGATIVES += [
    {
        "name": "rx_status_mapped_never_tested",
        "description": "the receive status is passed through a mapping helper whose result "
        "is stored and never tested",
        "mutation": lambda code: code.replace(
            "int main(void)\n",
            "static volatile int spi_err;\n\n"
            "static int spi_status_code(HAL_StatusTypeDef s)\n{\n    return (int)s;\n}\n\n"
            "int main(void)\n",
            1,
        ).replace(
            _RX_CHECK, "    SPI_CS_Deassert();\n    spi_err = spi_status_code(status);\n", 1
        ),
        "must_fail": ["spi_transfer_status_checked"],
    },
]
