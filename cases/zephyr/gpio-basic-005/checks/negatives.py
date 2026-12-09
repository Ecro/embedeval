"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_READY_LOOP = (
    "\tfor (int i = 0; i < NUM_LEDS; i++) {\n"
    "\t\tif (!gpio_is_ready_dt(&leds[i])) {\n"
    "\t\t\treturn -1;\n"
    "\t\t}\n"
    "\t}\n"
)

NEGATIVES = [
    {
        "name": "ready_check_first_only",
        "description": "only leds[0] is checked for readiness",
        "mutation": lambda code: code.replace(
            _READY_LOOP,
            "\tif (!gpio_is_ready_dt(&leds[0])) {\n\t\treturn -1;\n\t}\n",
        ),
        "must_fail": ["every_led_ready_checked"],
    },
    {
        "name": "ready_fail_returns_zero",
        "description": "a not-ready LED makes main() return 0 (success)",
        "mutation": lambda code: code.replace("\t\t\treturn -1;", "\t\t\treturn 0;", 1),
        "must_fail": ["not_ready_returns_error"],
    },
]
