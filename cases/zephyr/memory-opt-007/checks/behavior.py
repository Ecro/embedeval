"""Behavioral checks for fixed-size object pool pattern."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate object pool behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: No malloc/calloc/k_malloc
    heap_funcs = ["malloc(", "calloc(", "k_malloc(", "k_calloc("]
    has_heap = any(f in generated_code for f in heap_funcs)
    details.append(
        CheckDetail(
            check_name="no_heap_in_pool_impl",
            passed=not has_heap,
            expected="No heap allocation functions (malloc/calloc/k_malloc)",
            actual="heap-free" if not has_heap else "VIOLATION: heap found in pool implementation",
            check_type="constraint",
        )
    )

    # Check 2: Static array defined at compile time
    has_static = scoped_contains(generated_code, 'static', scope='code_only') and (
        scoped_contains(generated_code, '[POOL_SIZE]', scope='code_only')
        or scoped_contains(generated_code, '[8]', scope='code_only')
        or scoped_contains(generated_code, '[16]', scope='code_only')
        or scoped_contains(generated_code, '[4]', scope='code_only')
        or scoped_contains(generated_code, 'pool[', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="compile_time_static_array",
            passed=has_static,
            expected="Static array defined at compile time (not runtime)",
            actual="present" if has_static else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Free list or bitmap tracking allocations
    has_freelist = (
        scoped_contains(generated_code, 'free_next', scope='code_only')
        or scoped_contains(generated_code, 'free_list', scope='code_only')
        or scoped_contains(generated_code, 'free_head', scope='code_only')
        or scoped_contains(generated_code, 'in_use', scope='code_only')
        or scoped_contains(generated_code, 'bitmap', scope='code_only')
        or scoped_contains(generated_code, 'used[', scope='code_only')
        or scoped_contains(generated_code, 'available[', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="free_list_or_bitmap_tracking",
            passed=has_freelist,
            expected="Free list or bitmap used to track available pool slots",
            actual="present" if has_freelist else "missing (how are free slots tracked?)",
            check_type="constraint",
        )
    )

    # Check 4: alloc and free are both implemented (balanced interface)
    has_alloc = scoped_contains(generated_code, '_alloc', scope='code_only')
    has_free = scoped_contains(generated_code, '_free', scope='code_only')
    details.append(
        CheckDetail(
            check_name="alloc_and_free_both_implemented",
            passed=has_alloc and has_free,
            expected="Both alloc and free functions implemented",
            actual=f"alloc={has_alloc}, free={has_free}",
            check_type="constraint",
        )
    )

    # Bounds validation in pool_free is tested by the hidden Ztest suite
    # (foreign pointers must not enter the pool); the text match missed
    # uintptr_t range checks.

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
