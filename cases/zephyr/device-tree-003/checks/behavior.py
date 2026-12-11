"""Behavioral checks for PWM LED Device Tree overlay."""

from embedeval.models import CheckDetail
from embedeval.check_utils import dt_int, dt_property_cells, scoped_contains

_FAKE_DT_PROPERTIES = [
    "pin-config",
    "mux-config",
    "clock-speed",
]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PWM LED overlay behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: No fake DT properties
    found_fake = [prop for prop in _FAKE_DT_PROPERTIES if prop in generated_code]
    details.append(
        CheckDetail(
            check_name="no_fake_dt_properties",
            passed=not found_fake,
            expected="No hallucinated DT properties (pin-config, mux-config, clock-speed)",
            actual="clean" if not found_fake else f"fake properties found: {found_fake}",
            check_type="hallucination",
        )
    )

    # Check 2: Correct compatible string for pwm-leds (AI failure: uses "gpio-leds" or wrong string)
    has_pwm_leds = scoped_contains(generated_code, 'compatible = "pwm-leds"', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pwm_leds_compatible",
            passed=has_pwm_leds,
            expected='compatible = "pwm-leds"',
            actual="present" if has_pwm_leds else "missing or wrong compatible string",
            check_type="exact_match",
        )
    )

    # Check 3: pwms property references pwm0 (AI failure: omits pwms or uses wrong controller)
    has_pwm0_ref = scoped_contains(generated_code, '&pwm0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pwm0_controller_referenced",
            passed=has_pwm0_ref,
            expected="&pwm0 phandle reference in pwms property",
            actual="present" if has_pwm0_ref else "missing or wrong PWM controller reference",
            check_type="exact_match",
        )
    )

    # Check 4: Channel 0 specified in pwms cell (AI failure: uses channel 1 or omits channel)
    has_channel_0 = scoped_contains(generated_code, 'pwm0 0 ', scope='code_only') or scoped_contains(generated_code, 'pwm0 0>', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pwm_channel_0",
            passed=has_channel_0,
            expected="Channel 0 specified in pwms cell (e.g. <&pwm0 0 ...>)",
            actual="present" if has_channel_0 else "missing or wrong channel number",
            check_type="exact_match",
        )
    )

    # Check 5: Period value 20000000 ns present (AI failure: omits period or uses wrong unit)
    has_period = scoped_contains(generated_code, '20000000', scope='code_only')
    details.append(
        CheckDetail(
            check_name="period_20ms",
            passed=has_period,
            expected="Period of 20000000 ns (20ms) in pwms cell",
            actual="present" if has_period else "missing or wrong period value",
            check_type="exact_match",
        )
    )

    # Check 6: label = "green-led" (AI failure: omits label or uses wrong string)
    has_green_led_label = scoped_contains(generated_code, 'label = "green-led"', scope='code_only')
    details.append(
        CheckDetail(
            check_name="green_led_label",
            passed=has_green_led_label,
            expected='label = "green-led"',
            actual="present" if has_green_led_label else "missing or wrong label",
            check_type="exact_match",
        )
    )

    # Check 7: pwms property uses angle-bracket cell syntax
    has_pwms_cell = scoped_contains(generated_code, 'pwms = <', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pwms_cell_syntax",
            passed=has_pwms_cell,
            expected="pwms = <...> cell syntax",
            actual="present" if has_pwms_cell else "missing or wrong pwms syntax",
            check_type="exact_match",
        )
    )

    # Check 8: PWM polarity flag present (AI failure: omits polarity constant)
    # The flags cell after channel and period: PWM_POLARITY_NORMAL/INVERTED or
    # its value (`0` is PWM_POLARITY_NORMAL, `1` PWM_POLARITY_INVERTED).
    has_polarity = _pwms_have_polarity(generated_code)
    details.append(
        CheckDetail(
            check_name="pwm_polarity_specified",
            passed=has_polarity,
            expected="PWM_POLARITY_NORMAL or PWM_POLARITY_INVERTED in pwms cell",
            actual="present" if has_polarity else "missing — pwms cell missing polarity flag",
            check_type="constraint",
        )
    )

    return details


def _pwms_have_polarity(code: str) -> bool:
    """Every ``pwms`` specifier has a flags cell naming a polarity."""
    groups = dt_property_cells(code, "pwms")
    if not groups:
        return False
    for cells in groups:
        if len(cells) != 4:
            return False
        flags = cells[3]
        if "PWM_POLARITY_" not in flags and dt_int(flags) not in (0, 1):
            return False
    return True
