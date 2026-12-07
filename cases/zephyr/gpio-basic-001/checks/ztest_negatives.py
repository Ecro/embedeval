"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "set_instead_of_toggle",
        "description": "the callback turns the LED on instead of toggling it",
        "mutation": lambda code: code.replace(
            "\tgpio_pin_toggle_dt(&led);\n}", "\tgpio_pin_set_dt(&led, 1);\n}"
        ),
    },
    {
        "name": "callback_on_wrong_pin",
        "description": "the callback mask names the wrong pin",
        "mutation": lambda code: code.replace(
            "BIT(button.pin)", "BIT(button.pin + 1)"
        ),
    },
    {
        "name": "interrupt_not_enabled",
        "description": "the button interrupt is never configured",
        "mutation": lambda code: code.replace(
            "\tgpio_pin_interrupt_configure_dt(&button, GPIO_INT_EDGE_TO_ACTIVE);\n", ""
        ),
    },
    {
        "name": "led_starts_on",
        "description": "the LED starts on",
        "mutation": lambda code: code.replace(
            "gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE);",
            "gpio_pin_configure_dt(&led, GPIO_OUTPUT_ACTIVE);",
        ),
    },
]
