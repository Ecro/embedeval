"""Behavioral checks for ISR-deferred k_work processing."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
    has_output_call,
    has_sleep_call,
    strip_comments,
    strip_string_literals,
)
from embedeval.models import CheckDetail

# ISR forbidden APIs — subset relevant to strict ISR checking
# (printk is allowed in work_handler but not in actual ISR body)
_ISR_BODY_FORBIDDEN = [
    "k_malloc",
    "k_free",
    "printk",
    "printf",
    "k_sleep",
    "k_msleep",
    "k_mutex_lock",
]


def _check_isr_body_forbidden(isr_body: str) -> list[str]:
    """Check actual ISR body (not work handler) for forbidden APIs."""
    violations = []
    for api in _ISR_BODY_FORBIDDEN:
        if api in isr_body:
            violations.append(api)
    return list(set(violations))


_SUBMIT = re.compile(r"\bk_work_(?:submit|submit_to_queue|schedule|reschedule)\s*\(")


def _work_handlers(code: str) -> set[str]:
    """Handlers bound to a work item (k_work_init / K_WORK_DEFINE and delayable forms)."""
    return set(
        re.findall(
            r"\b(?:k_work_init(?:_delayable)?|K_WORK_(?:DELAYABLE_)?DEFINE)\s*\(\s*[^,]+,\s*(\w+)",
            strip_comments(code),
        )
    )


def _isr_bodies(code: str) -> dict[str, str]:
    """Bodies of the ISR-side functions, by name.

    The ISR is whatever function (other than main() and the work handler)
    submits the work item — models name it ``simulated_isr``, ``sensor_irq``,
    ``timer_expiry_fn``... If nothing but main/handler submits, fall back to
    functions whose name says isr/irq so the remaining checks still have a
    body to judge (and isr_submits_work fails).
    """
    bodies = dict(function_bodies(strip_string_literals(code)))
    skip = {"main"} | _work_handlers(code)
    submitting = {n: b for n, b in bodies.items() if n not in skip and _SUBMIT.search(b)}
    if submitting:
        return submitting
    return {
        n: b for n, b in bodies.items()
        if n not in skip and re.search(r"isr|irq", n, re.IGNORECASE)
    }


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate k_work deferred processing behavioral properties."""
    details: list[CheckDetail] = []

    isr_bodies = _isr_bodies(generated_code)
    isr_body = "\n".join(isr_bodies.values())

    # Check 1: ISR is minimal — no heavy work directly in ISR
    isr_has_heavy_work = bool(re.search(
        r'\bfor\s*\(|\bwhile\s*\(|\bprintk\b', isr_body
    ))
    details.append(
        CheckDetail(
            check_name="isr_is_minimal",
            passed=not isr_has_heavy_work,
            expected="ISR does minimal work (no loops, no printk)",
            actual="ISR has heavy work!" if isr_has_heavy_work else "minimal",
            check_type="constraint",
        )
    )

    # Check 2: k_work_submit inside ISR (deferred, not direct call)
    isr_submits = bool(_SUBMIT.search(isr_body))
    details.append(
        CheckDetail(
            check_name="isr_submits_work",
            passed=isr_submits,
            expected="ISR calls k_work_submit() to defer processing",
            actual="present" if isr_submits else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Work handler (whatever k_work_init/K_WORK_DEFINE binds) does
    # the actual processing (output or computation)
    code_only = strip_comments(generated_code)
    work_body = "\n".join(
        extract_function_body(code_only, name) or "" for name in _work_handlers(generated_code)
    )
    work_has_processing = has_output_call(work_body) or bool(re.search(
        r'\bfor\s*\(|\bwhile\s*\(|\bsum\b|\bprocess\b',
        work_body, re.IGNORECASE
    ))
    details.append(
        CheckDetail(
            check_name="work_handler_does_processing",
            passed=work_has_processing,
            expected="Work handler performs actual processing (loops, printk, etc.)",
            actual="present" if work_has_processing else "missing (empty handler?)",
            check_type="constraint",
        )
    )

    # Check 4: Event counter incremented atomically in ISR
    has_atomic_inc = bool(re.search(
        r'\batomic_(?:inc|add)\s*\(|\batomic_set\s*\([^,]+,\s*atomic_get',
        isr_body
    ))
    details.append(
        CheckDetail(
            check_name="atomic_counter_in_isr",
            passed=has_atomic_inc,
            expected="ISR increments event counter atomically (atomic_inc/atomic_add)",
            actual="present" if has_atomic_inc else "missing (non-atomic counter race)",
            check_type="constraint",
        )
    )

    # Check 5: k_sleep in main to allow work queue to drain
    has_sleep = has_sleep_call(extract_function_body(code_only, "main") or "")
    details.append(
        CheckDetail(
            check_name="k_sleep_for_drain",
            passed=has_sleep,
            expected="k_sleep()/k_msleep() in main to allow work queue to drain",
            actual="present" if has_sleep else "missing (work may not execute before exit)",
            check_type="constraint",
        )
    )

    # Check 6: Work item not accessed after submit without sync
    has_post_submit_access = bool(re.search(
        r'k_work_submit[^;]+;[^}]*my_work\.',
        generated_code, re.DOTALL
    ))
    details.append(
        CheckDetail(
            check_name="no_work_access_after_submit",
            passed=not has_post_submit_access,
            expected="Work item not accessed after submit without synchronization",
            actual="violation found" if has_post_submit_access else "clean",
            check_type="constraint",
        )
    )

    # Check 7: ISR body itself has no forbidden blocking calls
    # Only check the actual ISR body, not the work_handler
    # LLM failure: putting printk or k_malloc directly in the ISR body
    if isr_body:
        isr_violations = _check_isr_body_forbidden(isr_body)
    else:
        # If we couldn't identify ISR body, fall back to checking whole code
        # but exclude work_handler context by checking if printk is ONLY in work handler
        isr_violations = []
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr_body",
            passed=len(isr_violations) == 0,
            expected="No printk/k_malloc/k_sleep inside the ISR body (deferred to work handler)",
            actual="clean" if not isr_violations else f"violations in ISR: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 8: No cross-platform API contamination
    cross_platform = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_platform) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
            actual="clean" if not cross_platform else f"found: {[a for a, _ in cross_platform]}",
            check_type="constraint",
        )
    )

    return details
