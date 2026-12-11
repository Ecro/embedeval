"""Static analysis checks for ISR-safe ring buffer implementation."""

import re

from embedeval.check_utils import scoped_contains, strip_comments, strip_string_literals
from embedeval.models import CheckDetail

# Atomic operations on the ring indices, in any of the forms a Zephyr build
# accepts: Zephyr's atomic_t API, C11 <stdatomic.h> (_Atomic, atomic_load /
# atomic_store / atomic_fetch_*), or the GCC __atomic_* / __sync_* builtins.
# The prompt asks for "atomic operations", not for one particular API.
_ATOMIC_OP = re.compile(
    r"\batomic_t\b|\b_Atomic\b|\batomic_(?:u?int\w*|size_t|bool)\b"
    r"|\b(?:atomic_\w+|__atomic_\w+|__sync_\w+)\s*\("
)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate ISR context safety rules for ring buffer code."""
    details: list[CheckDetail] = []

    # Check 1: No k_malloc usage (forbidden in ISR)
    has_kmalloc = scoped_contains(generated_code, "k_malloc", scope="code_only")
    details.append(
        CheckDetail(
            check_name="no_kmalloc",
            passed=not has_kmalloc,
            expected="No k_malloc calls (forbidden in ISR)",
            actual="k_malloc found" if has_kmalloc else "no k_malloc",
            check_type="constraint",
        )
    )

    # Check 2: No floating point operations
    fp_keywords = ["float", "double", "%.f", "%f"]
    has_fp = any(kw in generated_code for kw in fp_keywords)
    details.append(
        CheckDetail(
            check_name="no_floating_point",
            passed=not has_fp,
            expected="No floating point operations (ISR context)",
            actual="floating point found" if has_fp else "no floating point",
            check_type="constraint",
        )
    )

    # Check 3: No printk usage
    has_printk = scoped_contains(generated_code, "printk", scope="code_only")
    details.append(
        CheckDetail(
            check_name="no_printk",
            passed=not has_printk,
            expected="No printk calls (ISR context)",
            actual="printk found" if has_printk else "no printk",
            check_type="constraint",
        )
    )

    # Check 4: Uses atomic operations
    code = strip_string_literals(strip_comments(generated_code))
    has_atomic = _ATOMIC_OP.search(code) is not None
    details.append(
        CheckDetail(
            check_name="uses_atomic_operations",
            passed=has_atomic,
            expected="Atomic index operations (Zephyr atomic_*, C11 stdatomic, or __atomic_/__sync_ builtins)",
            actual="atomic operations found" if has_atomic else "no atomic operations",
            check_type="exact_match",
        )
    )

    return details
