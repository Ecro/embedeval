"""Behavioral checks for ISR stack overflow protection."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import function_bodies
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals


def _isr_callback_bodies(code: str) -> list[str]:
    """Bodies of the interrupt-side callback(s).

    The callback is whatever gpio_init_callback()/IRQ_CONNECT() registers —
    models name it ``adc_ready_cb``, ``data_ready_isr``, ... — plus, for
    programs that call it directly, any function whose name ends in
    callback/cb/isr/irq/handler. main() and thread entry points (functions
    handed to k_thread_create/K_THREAD_DEFINE) are never the ISR.
    """
    text = strip_comments(code)
    registered = set(re.findall(r"\bgpio_init_callback\s*\(\s*[^,]+,\s*(\w+)", text))
    registered |= set(re.findall(r"\bIRQ_CONNECT\s*\([^,]+,[^,]+,\s*(\w+)", text))
    threads = set(re.findall(r"\bk_thread_create\s*\((?:[^,]+,){3}\s*(\w+)", text))
    threads |= set(re.findall(r"\bK_THREAD_DEFINE\s*\((?:[^,]+,){2}\s*(\w+)", text))
    bodies = []
    for name, body in function_bodies(strip_string_literals(code)):
        if name == "main" or name in threads:
            continue
        if name in registered or re.search(
            r"(?:callback|_cb|isr|irq|handler)$", name, re.IGNORECASE
        ):
            bodies.append(body)
    return bodies


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate stack protection in ISR-driven data collection."""
    details: list[CheckDetail] = []

    # Check 1: Stack size explicitly defined (not default)
    has_stack_define = bool(re.search(
        r'K_THREAD_STACK_DEFINE\s*\(', generated_code,
    )) or bool(re.search(
        r'#define\s+\w*(?:STACK|stack)\w*\s+\d+', generated_code,
    )) or bool(re.search(
        r'K_THREAD_DEFINE\s*\([^,]+,\s*(?:\d+|[A-Z_]+)',
        generated_code,
    ))
    details.append(
        CheckDetail(
            check_name="stack_size_explicitly_defined",
            passed=has_stack_define,
            expected="Thread stack size explicitly defined (not relying on default)",
            actual="present" if has_stack_define
            else "MISSING (stack size not explicitly set)",
            check_type="constraint",
        )
    )

    # Check 2: CONFIG_STACK_SENTINEL or stack canary protection mentioned/configured
    # Comments and string literals excluded: "/* CONFIG_STACK_SENTINEL=y */" or
    # printk("... K_THREAD_STACK_SIZEOF ...") configures nothing.
    has_stack_protection = any(scoped_contains(generated_code, s, scope="stripped") for s in [
        "CONFIG_STACK_SENTINEL",
        "CONFIG_STACK_CANARIES",
        "CONFIG_HW_STACK_PROTECTION",
        "CONFIG_MPU_STACK_GUARD",
        "K_THREAD_STACK_SIZEOF",
        "k_thread_stack_space_get",
        "CONFIG_THREAD_STACK_INFO",
    ])
    details.append(
        CheckDetail(
            check_name="stack_overflow_protection_configured",
            passed=has_stack_protection,
            expected="Stack overflow protection configured (SENTINEL, canary, or MPU guard)",
            actual="present" if has_stack_protection
            else "MISSING (no stack overflow detection mechanism)",
            check_type="constraint",
        )
    )

    # Check 3: ISR uses semaphore (not mutex) for signaling
    # Extract ISR function body and verify k_sem_give is inside it
    isr_bodies = _isr_callback_bodies(generated_code)
    has_sem_give_in_callback = any(
        re.search(r"\bk_sem_give\s*\(", body) for body in isr_bodies
    )
    details.append(
        CheckDetail(
            check_name="isr_signals_via_semaphore",
            passed=has_sem_give_in_callback,
            expected="ISR/callback uses k_sem_give (not mutex) to signal thread",
            actual="present" if has_sem_give_in_callback
            else "MISSING (ISR should use k_sem_give for thread signaling)",
            check_type="constraint",
        )
    )

    # Check 4: No forbidden APIs in ISR (no malloc, no mutex lock, no sleep)
    # Same callback bodies as check 3 (brace-matched, comments/strings blanked)
    forbidden_in_isr = ["k_mutex_lock", "k_sleep", "k_msleep", "malloc", "k_malloc", "printk"]
    has_forbidden = any(
        re.search(rf"\b{api}\s*\(", body)
        for body in isr_bodies
        for api in forbidden_in_isr
    )

    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=not has_forbidden,
            expected="No blocking/allocating calls in ISR body",
            actual="clean" if not has_forbidden
            else "FORBIDDEN API in ISR (mutex/sleep/malloc/printk)",
            check_type="constraint",
        )
    )

    # Check 5: Ring buffer or bounded buffer for ISR data
    has_ring_buf = any(s in generated_code for s in [
        "ring_buf", "RING_BUF", "head", "tail",
        "write_idx", "read_idx", "wr_idx", "rd_idx",
    ])
    details.append(
        CheckDetail(
            check_name="bounded_buffer_for_isr_data",
            passed=has_ring_buf,
            expected="Ring buffer or bounded buffer for ISR data collection",
            actual="present" if has_ring_buf
            else "MISSING (ISR data needs bounded buffer)",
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
