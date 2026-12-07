"""Behavioral checks for DMA scatter-gather multi-block transfer."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import resolve_define
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA scatter-gather behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Last block's next_block is NULL — a plain assignment, a
    # designated initializer, or the NULL arm of a ternary in a chaining loop
    # (``next_block = (i + 1 < N) ? &blk[i + 1] : NULL``).
    code_only = strip_string_literals(strip_comments(generated_code))
    _null = r"(?:NULL|0|\(\s*void\s*\*\s*\)\s*0)"
    has_null_termination = bool(
        re.search(rf"next_block\s*=\s*{_null}\s*[;,}}]", code_only)
        or re.search(rf"next_block\s*=[^;]*\?[^;]*:\s*\(?\s*{_null}\s*\)?\s*;", code_only)
        or re.search(rf"next_block\s*=[^;]*\?\s*\(?\s*{_null}\s*\)?\s*:", code_only)
    )
    details.append(
        CheckDetail(
            check_name="null_termination_on_last_block",
            passed=has_null_termination,
            expected="Last dma_block_config has next_block = NULL",
            actual="present" if has_null_termination else "missing - chain not terminated",
            check_type="constraint",
        )
    )

    # Check 2: block_count equals the three chained segments the prompt asks
    # for — a literal, any #define that resolves to 3, or ARRAY_SIZE() of a
    # 3-element descriptor array.
    def _count_value(expr: str) -> int | None:
        expr = expr.strip().strip("()").strip()
        if expr.isdigit():
            return int(expr)
        if re.fullmatch(r"\w+", expr):
            return resolve_define(generated_code, expr)
        arr = re.fullmatch(r"ARRAY_SIZE\s*\(\s*(\w+)\s*\)", expr)
        if arr:
            dim = re.search(
                rf"\bdma_block_config\s+{re.escape(arr.group(1))}\s*\[\s*(\w+)\s*\]",
                code_only,
            )
            if dim:
                return int(dim.group(1)) if dim.group(1).isdigit() else resolve_define(
                    generated_code, dim.group(1)
                )
        return None

    count_values = [
        _count_value(m.group(1))
        for m in re.finditer(r"\bblock_count\s*=\s*([^;,}\n]+)", code_only)
    ]
    has_matching_count = 3 in count_values
    details.append(
        CheckDetail(
            check_name="block_count_matches_descriptors",
            passed=has_matching_count,
            expected="block_count set to match number of chained descriptors (3)",
            actual="correct" if has_matching_count else f"block_count values resolved: {count_values}",
            check_type="constraint",
        )
    )

    # Check 3: Destination segments non-overlapping (offsets differ by block_size)
    # Heuristic: destination addresses contain stride increments (BLOCK_SIZE, 16, 32, etc.)
    has_stride = (
        scoped_contains(generated_code, 'BLOCK_SIZE', scope='code_only')
        or scoped_contains(generated_code, '+ 16', scope='code_only')
        or scoped_contains(generated_code, '+16', scope='code_only')
        or scoped_contains(generated_code, '* 2', scope='code_only')
        or scoped_contains(generated_code, '32', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="non_overlapping_destinations",
            passed=has_stride,
            expected="Destination addresses offset by block size (non-overlapping)",
            actual="likely correct" if has_stride else "possible overlap",
            check_type="constraint",
        )
    )

    # Check 4: Completion synchronization present
    has_sync = any(
        p in generated_code
        for p in ["k_sem_take", "k_sem_give", "dma_callback", "k_poll"]
    )
    details.append(
        CheckDetail(
            check_name="completion_synchronization",
            passed=has_sync,
            expected="DMA completion synchronization present",
            actual="present" if has_sync else "missing",
            check_type="constraint",
        )
    )

    # Check 5: dma_config before dma_start
    config_pos = find_in_code(generated_code, "dma_config(")
    start_pos = find_in_code(generated_code, "dma_start(")
    order_ok = config_pos != -1 and start_pos != -1 and config_pos < start_pos
    details.append(
        CheckDetail(
            check_name="config_before_start",
            passed=order_ok,
            expected="dma_config() called before dma_start()",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 6: Verification of destination content after transfer
    has_verify = (
        scoped_contains(generated_code, 'memcmp', scope='code_only')
        or (scoped_contains(generated_code, '==', scope='code_only') and (scoped_contains(generated_code, '0xAA', scope='code_only') or scoped_contains(generated_code, '0xBB', scope='code_only')))
        or "verify" in generated_code.lower()
        or scoped_contains(generated_code, 'OK', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="destination_verified",
            passed=has_verify,
            expected="Destination buffer content verified after scatter-gather",
            actual="present" if has_verify else "missing",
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
