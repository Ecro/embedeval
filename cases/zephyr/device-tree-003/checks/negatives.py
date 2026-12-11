"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_PWMS = "pwms = <&pwm0 0 20000000 PWM_POLARITY_NORMAL>;"

NEGATIVES = [
    {
        "name": "pwms_no_flags_cell",
        "description": "pwms specifier stops after the period: no polarity flags cell",
        "mutation": lambda code: code.replace(_PWMS, "pwms = <&pwm0 0 20000000>;", 1),
        "must_fail": ["pwm_polarity_specified"],
    },
    {
        "name": "pwms_flags_not_a_polarity",
        "description": "flags cell is a number that is no PWM polarity value",
        "mutation": lambda code: code.replace(_PWMS, "pwms = <&pwm0 0 20000000 7>;", 1),
        "must_fail": ["pwm_polarity_specified"],
    },
]
