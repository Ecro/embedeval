"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "never_turned_off",
        "description": "each LED is left on after its turn",
        "mutation": lambda code: code.replace("\t\t\tgpio_pin_set_dt(&leds[i], 0);\n", ""),
    },
    {
        "name": "reversed_order",
        "description": "runs led3 down to led0",
        "mutation": lambda code: code.replace(
            "\t\t\tgpio_pin_set_dt(&leds[i], 1);",
            "\t\t\ti = NUM_LEDS - 1 - i;\n\t\t\tgpio_pin_set_dt(&leds[i], 1);",
        ).replace(
            "\t\t\tgpio_pin_set_dt(&leds[i], 0);",
            "\t\t\tgpio_pin_set_dt(&leds[i], 0);\n\t\t\ti = NUM_LEDS - 1 - i;",
        ),
    },
    {
        "name": "wrong_period",
        "description": "100 ms per LED instead of 200",
        "mutation": lambda code: code.replace("k_sleep(K_MSEC(200));", "k_sleep(K_MSEC(100));"),
    },
    {
        "name": "skips_last_led",
        "description": "led3 never lights",
        "mutation": lambda code: code.replace(
            "\twhile (1) {\n\t\tfor (int i = 0; i < NUM_LEDS; i++) {",
            "\twhile (1) {\n\t\tfor (int i = 0; i < NUM_LEDS - 1; i++) {",
        ),
    },
]
