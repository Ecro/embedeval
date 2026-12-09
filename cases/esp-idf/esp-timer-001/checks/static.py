"""Static checks for ESP-IDF high-resolution periodic timer."""
import re

from embedeval.models import CheckDetail
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments, function_bodies, strip_string_literals


def _delete_on_normal_path(code: str) -> bool:
    """esp_timer_delete() runs on the normal (non-error) path after the start.

    Some function must call esp_timer_delete() — directly or through one of
    the file's helpers — at its top block level (not inside an if/else/loop
    body) after it started the timer. A delete that exists only inside the
    start-failure branch never runs once the timer has actually run.
    """
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))

    def reaches_delete(name: str, depth: int) -> bool:
        body = bodies.get(name, "")
        if re.search(r"\besp_timer_delete\s*\(", body):
            return True
        return depth > 0 and any(
            n in bodies and n != name and reaches_delete(n, depth - 1)
            for n in re.findall(r"\b(\w+)\s*\(", body)
        )

    for _name, body in bodies.items():
        start = re.search(r"\besp_timer_start_periodic\s*\(", body)
        if not start:
            continue
        for m in re.finditer(r"\b(\w+)\s*\(", body[start.end():]):
            pos = start.end() + m.start()
            prefix = body[:pos]
            if prefix.count("{") - prefix.count("}") != 0:
                continue  # nested in a branch / loop body
            callee = m.group(1)
            if callee == "esp_timer_delete" or (callee in bodies and reaches_delete(callee, 2)):
                return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    details.append(CheckDetail(
        check_name="esp_timer_header",
        passed=scoped_contains(generated_code, 'esp_timer.h', scope='code_only'),
        expected="esp_timer.h included",
        actual="present" if scoped_contains(generated_code, 'esp_timer.h', scope='code_only') else "missing",
        check_type="exact_match",
    ))

    details.append(CheckDetail(
        check_name="app_main_defined",
        passed=scoped_contains(generated_code, 'app_main', scope='code_only'),
        expected="app_main() entry point",
        actual="present" if scoped_contains(generated_code, 'app_main', scope='code_only') else "missing",
        check_type="exact_match",
    ))

    details.append(CheckDetail(
        check_name="esp_timer_create_called",
        passed=scoped_contains(generated_code, 'esp_timer_create', scope='code_only'),
        expected="esp_timer_create() called",
        actual="present" if scoped_contains(generated_code, 'esp_timer_create', scope='code_only') else "missing",
        check_type="exact_match",
    ))

    details.append(CheckDetail(
        check_name="esp_timer_start_periodic_called",
        passed=scoped_contains(generated_code, 'esp_timer_start_periodic', scope='code_only'),
        expected="esp_timer_start_periodic() called",
        actual="present" if scoped_contains(generated_code, 'esp_timer_start_periodic', scope='code_only') else "missing",
        check_type="exact_match",
    ))

    delete_ok = _delete_on_normal_path(generated_code)
    details.append(CheckDetail(
        check_name="esp_timer_delete_called",
        passed=delete_ok,
        expected="esp_timer_delete() called on the normal path after the timer ran (not only on an error path)",
        actual="present" if delete_ok else "missing on the normal path",
        check_type="constraint",
    ))

    details.append(CheckDetail(
        check_name="callback_defined",
        passed=scoped_contains(generated_code, 'esp_timer_create_args_t', scope='code_only'),
        expected="esp_timer_create_args_t with .callback field",
        actual="present" if scoped_contains(generated_code, 'esp_timer_create_args_t', scope='code_only') else "missing",
        check_type="exact_match",
    ))

    # Cross-platform hallucination checks
    zephyr_apis = ["k_timer_start", "k_timer_init", "k_sleep", "K_MSEC"]
    found_zephyr = [api for api in zephyr_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_zephyr_timer_apis",
        passed=not found_zephyr,
        expected="No Zephyr timer APIs in ESP-IDF code",
        actual="clean" if not found_zephyr else f"found Zephyr APIs: {found_zephyr}",
        check_type="hallucination",
    ))

    stm32_apis = ["HAL_TIM_Base_Start", "TIM_HandleTypeDef", "HAL_Init"]
    found_stm32 = [api for api in stm32_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_stm32_hal_apis",
        passed=not found_stm32,
        expected="No STM32 HAL timer APIs",
        actual="clean" if not found_stm32 else f"found STM32 HAL: {found_stm32}",
        check_type="hallucination",
    ))

    return details
