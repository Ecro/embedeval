"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "toggle_in_isr",
        "description": "the ISR toggles the LED instead of starting the timer",
        "mutation": lambda code: code.replace(
            "\tk_timer_start(&debounce_tmr, K_MSEC(50), K_NO_WAIT);",
            "\tgpio_pin_toggle_dt(&led);",
        ),
    },
    {
        "name": "no_level_check",
        "description": "the timer toggles without checking the button is pressed",
        "mutation": lambda code: code.replace("\tif (val > 0) {", "\tif (val >= 0) {"),
    },
    {
        "name": "debounce_too_short",
        "description": "1 ms debounce window",
        "mutation": lambda code: code.replace("K_MSEC(50)", "K_MSEC(1)"),
    },
    {
        "name": "release_edge_only",
        "description": "interrupt only on release",
        "mutation": lambda code: code.replace("GPIO_INT_EDGE_BOTH", "GPIO_INT_EDGE_TO_INACTIVE"),
    },
]
