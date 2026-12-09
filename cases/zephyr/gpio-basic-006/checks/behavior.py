"""Behavioral checks for GPIO interrupt debounce with timer application."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, strip_comments
from embedeval.check_utils import blank_comments, function_bodies, strip_string_literals

import re

# GPIO reads and LED writes the prompt forbids inside the interrupt callback.
_ISR_FORBIDDEN_GPIO = re.compile(
    r"\b(?:gpio_pin_get\w*|gpio_port_get\w*|gpio_pin_toggle\w*|gpio_pin_set\w*"
    r"|gpio_port_set\w*|gpio_port_clear\w*|gpio_port_toggle\w*)\s*\("
)


def isr_gpio_accesses(code: str) -> list[str]:
    """GPIO read/write calls reached from the gpio_init_callback() handler.

    The handler is whatever function gpio_init_callback() registers; calls
    into the file's own helpers are followed (two levels). Functions only
    referenced by pointer, such as the k_timer expiry function, are not
    entered: they do not run in the ISR.
    """
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))
    found: list[str] = []

    def walk(name: str, budget: int, seen: frozenset[str]) -> None:
        body = bodies.get(name, "")
        found.extend(m.group(0).rstrip("( ") for m in _ISR_FORBIDDEN_GPIO.finditer(body))
        if budget > 0:
            for callee in re.findall(r"\b(\w+)\s*\(", body):
                if callee in bodies and callee not in seen:
                    walk(callee, budget - 1, seen | {callee})

    for m in re.finditer(r"\bgpio_init_callback\s*\(\s*[^,]+,\s*&?\s*(\w+)", text):
        walk(m.group(1), 2, frozenset({m.group(1)}))
    return sorted(set(found))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate debounce behavioral properties and domain invariants."""
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: ISR starts timer, does NOT read GPIO directly inside (debounce pattern)
    # The ISR should call k_timer_start; gpio_pin_get should only be in timer callback
    has_timer_start = "k_timer_start" in stripped
    details.append(
        CheckDetail(
            check_name="isr_starts_timer",
            passed=has_timer_start,
            expected="k_timer_start called (from ISR to defer GPIO read)",
            actual="present" if has_timer_start else "missing",
            check_type="exact_match",
        )
    )

    # Check 1b: "do NOT read GPIO state or toggle LED inside the ISR" -- the
    # registered GPIO callback (and helpers it calls) must not touch the pins.
    isr_gpio = isr_gpio_accesses(generated_code)
    details.append(
        CheckDetail(
            check_name="isr_does_not_access_gpio",
            passed=not isr_gpio,
            expected="GPIO interrupt callback only (re)starts the timer; no pin reads or writes",
            actual="clean" if not isr_gpio else f"ISR calls {isr_gpio}",
            check_type="constraint",
        )
    )

    # Check 2: Timer uses 50ms (or similar short debounce window)
    has_50ms = "K_MSEC(50)" in stripped or "50" in stripped
    details.append(
        CheckDetail(
            check_name="debounce_50ms_window",
            passed=has_50ms,
            expected="50ms debounce delay used",
            actual="present" if has_50ms else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: gpio_pin_get_dt used in timer callback to read stable state
    has_pin_get = "gpio_pin_get_dt" in stripped or "gpio_pin_get" in stripped
    details.append(
        CheckDetail(
            check_name="stable_state_read_in_callback",
            passed=has_pin_get,
            expected="gpio_pin_get_dt() called (reads stable state after debounce)",
            actual="present" if has_pin_get else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: gpio_callback registered before k_sleep
    add_cb_pos = stripped.find("gpio_add_callback")
    sleep_pos = stripped.find("k_sleep")
    order_ok = add_cb_pos != -1 and sleep_pos != -1 and add_cb_pos < sleep_pos
    details.append(
        CheckDetail(
            check_name="callback_registered_before_sleep",
            passed=order_ok,
            expected="gpio_add_callback called before k_sleep(K_FOREVER)",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 5: Device ready checks present
    has_ready = any(
        p in stripped for p in ["gpio_is_ready_dt", "device_is_ready"]
    )
    details.append(
        CheckDetail(
            check_name="device_ready_checks",
            passed=has_ready,
            expected="gpio_is_ready_dt() or device_is_ready() called",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Cross-platform — no FreeRTOS timer APIs
    has_freertos = any(
        p in stripped for p in ["xTimerCreate", "vTimerSetTimerID", "xTimerStart"]
    )
    details.append(
        CheckDetail(
            check_name="no_freertos_timer_apis",
            passed=not has_freertos,
            expected="No FreeRTOS timer APIs (wrong RTOS)",
            actual="FreeRTOS API found" if has_freertos else "clean",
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
