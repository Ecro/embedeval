"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_CLK = "    __HAL_RCC_USART2_CLK_ENABLE();\n\n"
_INIT = "    HAL_UART_Init(&huart2);\n"
_REARM = (
    "        /* Re-arm interrupt receive */\n"
    "        HAL_UART_Receive_IT(&huart2, &rx_byte, 1);\n"
)

NEGATIVES = [
    {
        "name": "clock_enabled_after_uart_init",
        "description": "USART2 clock is enabled only after HAL_UART_Init — the init writes "
        "to an unclocked peripheral and the configuration is lost.",
        "mutation": lambda code: code.replace(_CLK, "").replace(
            _INIT, _INIT + "    __HAL_RCC_USART2_CLK_ENABLE();\n"
        ),
        "must_fail": ["uart_clock_before_init"],
    },
    {
        "name": "uart_clock_never_enabled",
        "description": "USART2 clock is never enabled.",
        "mutation": lambda code: code.replace(_CLK, ""),
        "must_fail": ["uart_clock_before_init"],
    },
    {
        "name": "rx_callback_not_rearmed",
        "description": "RxCpltCallback echoes but never re-arms HAL_UART_Receive_IT "
        "(only the error callback does) — reception stops after the first byte.",
        "mutation": lambda code: code.replace(_REARM, ""),
        "must_fail": ["receive_it_rearmed_in_callback"],
    },
    {
        "name": "rx_callback_helper_does_not_rearm",
        "description": "RxCpltCallback calls a helper that only transmits — the helper "
        "indirection must not hide the missing re-arm.",
        "mutation": lambda code: code.replace(
            _REARM, "        echo_done();\n"
        ).replace(
            "/* Called when receive complete */\n",
            "static void echo_done(void)\n{\n"
            "    HAL_UART_Transmit(&huart2, (uint8_t *)\"HAL_UART_Receive_IT(\", 1, 10);\n}\n\n"
            "/* Called when receive complete */\n",
        ),
        "must_fail": ["receive_it_rearmed_in_callback"],
    },
    {
        "name": "error_callback_noop",
        "description": "the error callback no longer re-arms reception, so an overrun ends the echo for good",
        "mutation": lambda code: code.replace(
            "        /* Clear error and re-arm receive */\n        HAL_UART_Receive_IT(&huart2, &rx_byte, 1);\n",
            "",
            1,
        ),
        "must_fail": ["error_callback_restarts_reception"],
    },
]

NEGATIVES += [
    {
        "name": "irq_handler_empty",
        "description": "USART2_IRQHandler does not call HAL_UART_IRQHandler: RXNE is never "
        "serviced and the receive callback never runs",
        "mutation": lambda code: code.replace(
            "void USART2_IRQHandler(void)\n{\n    HAL_UART_IRQHandler(&huart2);\n}",
            "void USART2_IRQHandler(void)\n{\n}",
            1,
        ),
        "must_fail": ["irq_handler_services_peripheral"],
    },
]
