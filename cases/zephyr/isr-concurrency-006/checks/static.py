"""Static analysis checks for ISR-safe FIFO with k_fifo."""

from embedeval.models import CheckDetail
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments

import re

# A first member k_fifo can use as its link word.
_LINK_FIRST = re.compile(
    r"^\s*(?:(?:const|volatile)\s+)*(?:void\s*\*|(?:struct\s+)?\w+\s*\*"
    r"|sys_s?f?node_t\b|sys_dnode_t\b|u?intptr_t\b)"
)


def fifo_struct_problems(code: str) -> list[str]:
    """Struct layouts that break k_fifo_put(): k_fifo stores its link in the
    first word of each item, so an item struct needs a pointer-sized first
    member, and a reserved/link member anywhere else is overwritten data."""
    text = blank_comments(code)
    if not re.search(r"\bk_fifo_put\s*\(", text):
        return []
    link_first = False
    problems: list[str] = []
    for m in re.finditer(r"\bstruct\s+(\w*)\s*\{([^{}]*)\}", text):
        members = [x.strip() for x in m.group(2).split(";") if x.strip()]
        if not members:
            continue
        if _LINK_FIRST.match(members[0]):
            link_first = True
        for later in members[1:]:
            if re.search(r"\b\w*(?:reserved|fifo_link|snode)\w*\s*$", later):
                problems.append(f"struct {m.group(1) or '<anon>'}: '{later}' is not the first member")
    if not link_first:
        problems.append("no struct has a pointer-sized first member for the k_fifo link")
    return problems


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate ISR-safe k_fifo usage constraints."""
    details: list[CheckDetail] = []

    # Check 1: kernel header included
    has_kernel_h = scoped_contains(generated_code, 'zephyr/kernel.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="kernel_header_included",
            passed=has_kernel_h,
            expected="zephyr/kernel.h included",
            actual="present" if has_kernel_h else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: k_fifo used (not FreeRTOS xQueue)
    has_kfifo = scoped_contains(generated_code, 'k_fifo', scope='code_only')
    details.append(
        CheckDetail(
            check_name="uses_k_fifo",
            passed=has_kfifo,
            expected="k_fifo used (not FreeRTOS xQueueSendFromISR)",
            actual="present" if has_kfifo else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: No FreeRTOS APIs
    freertos_apis = ["xQueueSendFromISR", "xQueueReceive", "xQueueCreate", "QueueHandle_t"]
    has_freertos = any(api in generated_code for api in freertos_apis)
    details.append(
        CheckDetail(
            check_name="no_freertos_apis",
            passed=not has_freertos,
            expected="No FreeRTOS queue APIs (xQueueSendFromISR etc.)",
            actual="FreeRTOS API found" if has_freertos else "clean",
            check_type="constraint",
        )
    )

    # Check 4: k_fifo_put present (ISR side)
    has_put = scoped_contains(generated_code, 'k_fifo_put', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_fifo_put_present",
            passed=has_put,
            expected="k_fifo_put() called (ISR-safe enqueue)",
            actual="present" if has_put else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: k_fifo_get present (thread side)
    has_get = scoped_contains(generated_code, 'k_fifo_get', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_fifo_get_present",
            passed=has_get,
            expected="k_fifo_get() called (thread-side dequeue)",
            actual="present" if has_get else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: No k_malloc calls (forbidden in ISR; ignore mentions in comments)
    import re
    # Strip single-line and block comments before checking
    code_no_comments = re.sub(r'/\*.*?\*/', '', generated_code, flags=re.DOTALL)
    code_no_comments = re.sub(r'//[^\n]*', '', code_no_comments)
    has_kmalloc = bool(re.search(r'\bk_malloc\s*\(', code_no_comments))
    details.append(
        CheckDetail(
            check_name="no_k_malloc",
            passed=not has_kmalloc,
            expected="No k_malloc (forbidden in ISR; use static pool)",
            actual="k_malloc found" if has_kmalloc else "clean",
            check_type="constraint",
        )
    )

    # Check 7: the FIFO item struct reserves its FIRST word for the kernel
    # (k_fifo_put() writes its list link there). Any member name is fine; a
    # payload placed before the reserved word is silently overwritten.
    layout_problems = fifo_struct_problems(generated_code)
    details.append(
        CheckDetail(
            check_name="fifo_reserved_field",
            passed=not layout_problems,
            expected="FIFO item struct starts with a reserved pointer (e.g. void *fifo_reserved)",
            actual="first member reserved" if not layout_problems else "; ".join(layout_problems),
            check_type="constraint",
        )
    )

    return details
