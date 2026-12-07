"""Static analysis checks for ISR-deferred k_work processing."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals

# Ways a program makes its simulated interrupt fire (besides calling the ISR).
_ISR_TRIGGERS = [
    "k_timer_start",
    "irq_offload",
    "irq_enable",
    "NVIC_SetPendingIRQ",
    "gpio_pin_interrupt_configure",
    "gpio_pin_interrupt_configure_dt",
]


def _isr_functions(code: str) -> list[str]:
    """Functions other than main/the work handler that submit the work item."""
    handlers = set(
        re.findall(
            r"\b(?:k_work_init(?:_delayable)?|K_WORK_(?:DELAYABLE_)?DEFINE)\s*\(\s*[^,]+,\s*(\w+)",
            strip_comments(code),
        )
    )
    submit = re.compile(r"\bk_work_(?:submit|submit_to_queue|schedule|reschedule)\s*\(")
    return [
        name
        for name, body in function_bodies(strip_string_literals(code))
        if name != "main" and name not in handlers and submit.search(body)
    ]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate k_work ISR safety constraints."""
    details: list[CheckDetail] = []

    # Check 1: struct k_work declared
    has_kwork = scoped_contains(generated_code, 'struct k_work', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_work_declared",
            passed=has_kwork,
            expected="struct k_work declared",
            actual="present" if has_kwork else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: k_work_init called (LLM failure: missing init, or called inside ISR)
    has_init = scoped_contains(generated_code, 'k_work_init', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_work_init_called",
            passed=has_init,
            expected="k_work_init() called (in main, before ISR fires)",
            actual="present" if has_init else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: k_work_init NOT called inside isr_handler (must be before ISR fires)
    isr_block = re.search(
        r'(isr_handler|ISR|irq_handler)\s*\([^{]*\)\s*\{([^}]*)\}',
        generated_code, re.IGNORECASE | re.DOTALL
    )
    isr_has_init = False
    if isr_block:
        isr_has_init = "k_work_init" in isr_block.group(2)
    details.append(
        CheckDetail(
            check_name="k_work_init_not_in_isr",
            passed=not isr_has_init,
            expected="k_work_init() must NOT be called inside ISR",
            actual="violation found" if isr_has_init else "clean",
            check_type="constraint",
        )
    )

    # Check 4: k_work_submit called in ISR (triggers deferred processing)
    has_submit = scoped_contains(generated_code, 'k_work_submit', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_work_submit_called",
            passed=has_submit,
            expected="k_work_submit() called",
            actual="present" if has_submit else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Work handler takes struct k_work * parameter (correct signature)
    has_correct_sig = bool(re.search(
        r'\w+\s*\(\s*struct\s+k_work\s*\*', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="work_handler_correct_signature",
            passed=has_correct_sig,
            expected="Work handler takes (struct k_work *) parameter",
            actual="present" if has_correct_sig else "missing or wrong signature",
            check_type="constraint",
        )
    )

    # Check 6: work item initialised before the first simulated interrupt.
    # Follows the call flow (an ISR called from a k_timer expiry function
    # defined above main() is not "before init"); a statically defined
    # K_WORK_DEFINE item is initialised before main() runs.
    static_init = scoped_contains(generated_code, "K_WORK_DEFINE", scope="code_only") or \
        scoped_contains(generated_code, "K_WORK_DELAYABLE_DEFINE", scope="code_only")
    init_ok = static_init or ordered_in_call_flow(
        generated_code,
        ["k_work_init", "k_work_init_delayable"],
        _isr_functions(generated_code) + _ISR_TRIGGERS,
    )
    details.append(
        CheckDetail(
            check_name="init_before_isr_call",
            passed=init_ok,
            expected="k_work_init() before first ISR-like function call in main",
            actual="correct" if init_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    return details
