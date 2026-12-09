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
