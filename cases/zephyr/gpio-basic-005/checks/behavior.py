"""Behavioral checks for multi-LED sequential blink application."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import api_called_repeatedly, blank_comments, strip_string_literals

import re

_READY = ["gpio_is_ready_dt", "device_is_ready"]


def _stmt_after(text: str, pos: int) -> str:
    """The statement at ``pos``: a ``{...}`` block or up to the next ``;``."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        depth = 0
        for i in range(pos, len(text)):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            if depth == 0:
                return text[pos:i + 1]
        return text[pos:]
    end = text.find(";", pos)
    return text[pos:] if end == -1 else text[pos:end + 1]


def not_ready_branches(code: str, apis: list[str]) -> list[str]:
    """Bodies of the ``if`` statements that test a readiness call for failure
    (``if (!gpio_is_ready_dt(..))``, ``if (gpio_is_ready_dt(..) == false)``)."""
    text = strip_string_literals(blank_comments(code))
    names = "|".join(map(re.escape, apis))
    out: list[str] = []
    for m in re.finditer(r"\bif\s*\(", text):
        depth, close = 0, -1
        for i in range(m.end() - 1, len(text)):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            if depth == 0:
                close = i + 1
                break
        if close == -1:
            continue
        cond = text[m.end():close - 1]
        if re.search(rf"!\s*\(?\s*(?:{names})\s*\(", cond) or re.search(
            rf"\b(?:{names})\s*\([^;]*?\)\s*==\s*(?:false|0)\b", cond
        ):
            out.append(_stmt_after(text, close))
    return out


def failure_returns_error(branch: str, code: str = "") -> bool:
    """The branch reports failure: returns a negative value (literal, errno or
    a ``#define``d negative constant), stores one for a later return
    (``ret = -ENODEV; break;``), or jumps to an error label."""
    if re.search(r"\breturn\s*\(?\s*-\s*\w", branch):
        return True
    for name in re.findall(r"\breturn\s+\(?\s*([A-Za-z_]\w*)", branch):
        if re.search(rf"#define\s+{name}\s+\(?\s*-\s*\w", code):
            return True
    if re.search(r"\b\w+\s*=\s*\(?\s*-\s*\w", branch):
        return True
    return bool(re.search(r"\bgoto\s+\w+\s*;", branch))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate multi-LED GPIO behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: All LED pins configured as output before the main loop
    # (AI failure: calling gpio_pin_set_dt on unconfigured pins)
    has_output_config = scoped_contains(generated_code, 'GPIO_OUTPUT', scope='code_only')
    config_pos = find_in_code(generated_code, "gpio_pin_configure")
    set_pos = find_in_code(generated_code, "gpio_pin_set_dt")
    toggle_pos = find_in_code(generated_code, "gpio_pin_toggle_dt")
    first_drive_pos = min(
        p for p in [set_pos, toggle_pos] if p != -1
    ) if any(p != -1 for p in [set_pos, toggle_pos]) else -1

    pins_configured_before_drive = (
        has_output_config
        and config_pos != -1
        and first_drive_pos != -1
        and config_pos < first_drive_pos
    )
    details.append(
        CheckDetail(
            check_name="pins_configured_as_output_before_drive",
            passed=pins_configured_before_drive,
            expected="gpio_pin_configure_dt with GPIO_OUTPUT called before any gpio_pin_set_dt",
            actual="correct order" if pins_configured_before_drive else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Device ready check for LEDs (AI failure: no gpio_is_ready_dt call)
    has_ready_check = any(
        p in generated_code
        for p in ["gpio_is_ready_dt", "device_is_ready"]
    )
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready_check,
            expected="gpio_is_ready_dt() or device_is_ready() called for each LED",
            actual="present" if has_ready_check else "missing",
            check_type="constraint",
        )
    )

    # Check 2b: "Verify every LED device is ready": a readiness call that can
    # run once per LED -- in a loop, several call sites, or a helper called
    # repeatedly. A single check of leds[0] covers one LED.
    every_led = any(api_called_repeatedly(generated_code, api) for api in _READY)
    details.append(
        CheckDetail(
            check_name="every_led_ready_checked",
            passed=every_led,
            expected="gpio_is_ready_dt() checked for every LED (loop or one call per LED)",
            actual="present" if every_led else "only one readiness check for four LEDs",
            check_type="constraint",
        )
    )

    # Check 2c: "return -1 if any fails": every not-ready branch reports an
    # error (negative return, or a negative status returned later).
    branches = not_ready_branches(generated_code, _READY)
    fails_closed = bool(branches) and all(
        failure_returns_error(b, generated_code) for b in branches
    )
    details.append(
        CheckDetail(
            check_name="not_ready_returns_error",
            passed=fails_closed,
            expected="main() returns -1 (an error) when an LED device is not ready",
            actual="error returned" if fails_closed else "not-ready path does not return an error",
            check_type="constraint",
        )
    )

    # Check 3: Delay between LED activations (AI failure: no sleep causes all LEDs
    # to appear constantly on or pattern too fast to observe)
    has_sleep = any(p in generated_code for p in ["k_sleep", "k_msleep"])
    details.append(
        CheckDetail(
            check_name="delay_between_leds",
            passed=has_sleep,
            expected="k_sleep or k_msleep between LED activations",
            actual="present" if has_sleep else "missing",
            check_type="constraint",
        )
    )

    # Check 4: Sequential pattern — LEDs turned on then off one at a time
    # Look for both set(1) and set(0) or toggle pattern
    has_on = any(p in generated_code for p in ["gpio_pin_set_dt", "gpio_pin_toggle_dt"])
    has_off_or_toggle = (
        scoped_contains(generated_code, 'gpio_pin_set_dt', scope='code_only')
        and (scoped_contains(generated_code, ', 0)', scope='code_only') or scoped_contains(generated_code, ',0)', scope='code_only'))
    ) or scoped_contains(generated_code, 'gpio_pin_toggle_dt', scope='code_only')
    details.append(
        CheckDetail(
            check_name="leds_turned_on_and_off",
            passed=has_on and has_off_or_toggle,
            expected="Each LED turned on then off (or toggled) in sequence",
            actual="present" if (has_on and has_off_or_toggle) else "missing off step",
            check_type="exact_match",
        )
    )

    # Check 5: Infinite loop present for continuous cycling
    has_loop = any(p in generated_code for p in ["while (1)", "while(1)", "for (;;)", "for(;;)"])
    details.append(
        CheckDetail(
            check_name="infinite_loop_present",
            passed=has_loop,
            expected="Infinite outer loop for continuous LED chaser",
            actual="present" if has_loop else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: LED array or repeated operations for all 4 LEDs
    # (AI failure: only wiring up led0 and forgetting led1..led3)
    covers_multiple_leds = (
        generated_code.count("led") >= 4
        or scoped_contains(generated_code, 'NUM_LEDS', scope='code_only')
        or scoped_contains(generated_code, 'ARRAY_SIZE', scope='code_only')
        or all(f"led{i}" in generated_code for i in range(1, 4))
    )
    details.append(
        CheckDetail(
            check_name="all_leds_driven",
            passed=covers_multiple_leds,
            expected="All 4 LEDs driven in sequence (not just led0)",
            actual="all LEDs covered" if covers_multiple_leds else "incomplete — missing LEDs",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
