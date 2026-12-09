"""Behavioral checks for ESP-IDF high-resolution periodic timer."""
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies, strip_string_literals

import re


def result_checked(code: str, api: str, depth: int = 2) -> bool:
    """True when some call of ``api`` has its esp_err_t result checked.

    Accepts ESP_ERROR_CHECK*/ESP_*_ON_ERROR wrappers, a call inside an ``if``
    condition, ``var = api(...)`` followed by a test of ``var``, and a helper
    that returns the result (``return api(...)`` or ``return var``) to a caller
    that checks it -- followed up to ``depth`` helper levels. A bare call
    statement, or one cast to (void), is not a check.
    """
    bodies = function_bodies(strip_string_literals(code))

    def checked(name: str, budget: int) -> bool:
        for fname, body in bodies:
            for m in re.finditer(rf"\b{re.escape(name)}\s*\(", body):
                pre = re.split(r"[;{}]", body[: m.start()])[-1]
                if re.search(r"\bESP_\w*(?:ERROR_CHECK|ON_ERROR)\w*\s*\(\s*$", pre):
                    return True
                if re.search(r"\b(?:if|while)\s*\(", pre):
                    return True
                assign = re.search(r"(\w+)\s*=\s*$", pre)
                rest = body[m.end():]
                if assign:
                    var = re.escape(assign.group(1))
                    # a test after the variable is reassigned checks another call
                    reassigned = re.search(rf"\b{var}\s*=(?!=)", rest)
                    if reassigned:
                        rest = rest[: reassigned.start()]
                    tested = (
                        rf"\b{var}\s*(?:!=|==)|(?:!=|==)\s*{var}\b"
                        rf"|\bif\s*\(\s*!?\s*{var}\s*\)"
                        rf"|\bESP_\w*(?:ERROR_CHECK|ON_ERROR)\w*\s*\(\s*{var}\b"
                    )
                    if re.search(tested, rest):
                        return True
                    if re.search(rf"\breturn\s+{var}\s*;", rest) and budget > 0:
                        if checked(fname, budget - 1):
                            return True
                elif re.search(r"\breturn\s*$", pre) and budget > 0:
                    if checked(fname, budget - 1):
                        return True
        return False

    return checked(api, depth)



def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Check 1: Callback function defined (must be a proper function, not a lambda)
    has_callback_fn = scoped_contains(generated_code, '.callback', scope='code_only') and scoped_contains(generated_code, 'void', scope='code_only')
    details.append(CheckDetail(
        check_name="callback_function_defined",
        passed=has_callback_fn,
        expected="Callback function defined and assigned via .callback field",
        actual="present" if has_callback_fn else "missing",
        check_type="constraint",
    ))

    # Checks 2-3: "Handle all esp_err_t return values" -- the create, start
    # and delete results must each be tested (ESP_ERROR_CHECK, an if on the
    # call or on the variable it was stored in, or a helper returning it to a
    # caller that tests it). A test of the same variable after it was
    # reassigned by a later call does not count.
    for api, name in (
        ("esp_timer_create", "esp_timer_create_error_checked"),
        ("esp_timer_start_periodic", "esp_timer_start_error_checked"),
        ("esp_timer_delete", "esp_timer_delete_error_checked"),
    ):
        ok = result_checked(generated_code, api)
        details.append(CheckDetail(
            check_name=name,
            passed=ok,
            expected=f"{api}() return value checked",
            actual="present" if ok else "missing (result ignored)",
            check_type="constraint",
        ))

    # Check 4: esp_timer_stop called (timer stopped when done)
    has_stop = scoped_contains(generated_code, 'esp_timer_stop', scope='code_only')
    details.append(CheckDetail(
        check_name="esp_timer_stop_called",
        passed=has_stop,
        expected="esp_timer_stop() called to stop the timer",
        actual="present" if has_stop else "missing (timer never stopped)",
        check_type="constraint",
    ))

    # Check 5: No FreeRTOS software timer mixing
    freertos_timer_apis = ["xTimerCreate", "xTimerStart", "xTimerStop"]
    found_freertos = [api for api in freertos_timer_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_freertos_timer_mixing",
        passed=not found_freertos,
        expected="Use esp_timer only (not FreeRTOS xTimer)",
        actual="clean" if not found_freertos else f"found FreeRTOS timer APIs: {found_freertos}",
        check_type="constraint",
    ))

    # Check 6: Timer period uses microseconds (1,000,000 for 1 second)
    # Allow for various forms: 1000000, 1000000ULL, 1000000LL, etc.
    import re
    has_1s_period = bool(re.search(r"1[_,]?000[_,]?000", generated_code))
    details.append(CheckDetail(
        check_name="timer_period_1_second",
        passed=has_1s_period,
        expected="Timer period = 1,000,000 us (1 second)",
        actual="present" if has_1s_period else "missing or wrong period value",
        check_type="constraint",
    ))

    # Check 7: No Zephyr timer APIs
    zephyr_timer_apis = ["k_timer_start", "k_timer_init", "k_timer_stop"]
    found_zephyr = [api for api in zephyr_timer_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_zephyr_timer_apis",
        passed=not found_zephyr,
        expected="No Zephyr timer APIs",
        actual="clean" if not found_zephyr else f"found Zephyr: {found_zephyr}",
        check_type="hallucination",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "FreeRTOS"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
