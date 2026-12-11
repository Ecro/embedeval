"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "led_port_unclocked",
        "description": "GPIOD is configured without its clock enabled (only GPIOA is clocked), "
        "so the LED pin configuration never takes effect",
        "mutation": lambda code: code.replace("    __HAL_RCC_GPIOD_CLK_ENABLE();\n", "", 1),
        "must_fail": ["each_port_clocked_before_init"],
    },
    {
        "name": "button_port_unclocked",
        "description": "GPIOA is configured without its clock enabled (only GPIOD is clocked), "
        "so the button pin and its EXTI line are never set up",
        "mutation": lambda code: code.replace("    __HAL_RCC_GPIOA_CLK_ENABLE();\n", "", 1),
        "must_fail": ["each_port_clocked_before_init"],
    },
    {
        "name": "led_port_clocked_after_init",
        "description": "GPIOD's clock is enabled only after HAL_GPIO_Init has written its registers",
        "mutation": lambda code: code.replace("    __HAL_RCC_GPIOD_CLK_ENABLE();\n", "", 1).replace(
            "    HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);\n",
            "    HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);\n    __HAL_RCC_GPIOD_CLK_ENABLE();\n",
            1,
        ),
        "must_fail": ["each_port_clocked_before_init"],
    },
]

NEGATIVES += [
    {
        "name": "irq_handler_wrong_pin",
        "description": "EXTI0_IRQHandler services GPIO_PIN_1: the PA0 pending bit is never "
        "cleared (IRQ storm) and the callback never sees the button pin",
        "mutation": lambda code: code.replace(
            "HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_0);", "HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_1);", 1
        ),
        "must_fail": ["exti_handler_pin_matches_line"],
    },
    {
        "name": "irq_handler_empty",
        "description": "EXTI0_IRQHandler is empty: the pending bit is never cleared",
        "mutation": lambda code: code.replace("    HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_0);\n", "", 1),
        "must_fail": ["irq_handler_services_peripheral"],
    },
]

NEGATIVES += [
    {
        "name": "led_clock_macro_never_invoked",
        "description": "GPIOD's clock enable is wrapped in a board macro that is defined "
        "but never called, so PD12 is configured unclocked",
        "mutation": lambda code: code.replace(
            '#include "stm32f4xx_hal.h"\n',
            '#include "stm32f4xx_hal.h"\n\n#define LED_PORT_CLK_ENABLE() __HAL_RCC_GPIOD_CLK_ENABLE()\n',
            1,
        ).replace("    __HAL_RCC_GPIOD_CLK_ENABLE();\n", "", 1),
        "must_fail": ["each_port_clocked_before_init"],
    },
    {
        "name": "led_clock_macro_invoked_after_init",
        "description": "GPIOD's clock is enabled through a board macro, but only after "
        "HAL_GPIO_Init has written the port's registers",
        "mutation": lambda code: code.replace(
            '#include "stm32f4xx_hal.h"\n',
            '#include "stm32f4xx_hal.h"\n\n#define LED_PORT_CLK_ENABLE() __HAL_RCC_GPIOD_CLK_ENABLE()\n',
            1,
        )
        .replace("    __HAL_RCC_GPIOD_CLK_ENABLE();\n", "", 1)
        .replace(
            "    HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);\n",
            "    HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);\n    LED_PORT_CLK_ENABLE();\n",
            1,
        ),
        "must_fail": ["each_port_clocked_before_init"],
    },
]
