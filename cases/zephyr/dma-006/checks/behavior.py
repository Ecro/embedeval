"""Behavioral checks for DMA with buffer alignment requirements."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, strip_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


_ALIGN_RE = re.compile(
    r"(?:__aligned|\b_?[Aa]lignas|__attribute__\s*\(\s*\(\s*aligned)\s*\(\s*([^()]*(?:\([^()]*\)[^()]*)*)\)"
)
# Kconfig cache-line symbols are at least 32 wherever they exist.
_CACHE_LINE_NAMES = {"CONFIG_DCACHE_LINE_SIZE", "CONFIG_CACHE_LINE_SIZE"}


def _resolve(code: str, expr: str, depth: int = 4) -> int | None:
    """Integer value of an alignment expression: literal or #define chain."""
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    m = re.fullmatch(r"(0[xX][0-9a-fA-F]+|\d+)[uUlL]*", expr)
    if m:
        return int(m.group(1), 0)
    if expr in _CACHE_LINE_NAMES:
        return 32
    st = re.fullmatch(r"sizeof\s*\(\s*u?int(8|16|32|64)_t\s*\)", expr)
    if st:
        return int(st.group(1)) // 8
    if depth == 0 or not re.fullmatch(r"[A-Za-z_]\w*", expr):
        return None
    d = re.search(rf"^\s*#\s*define\s+{expr}\s+(.+?)\s*$", code, re.MULTILINE)
    return _resolve(code, d.group(1), depth - 1) if d else None


def _alignment_values(code: str) -> list[tuple[str, int | None]]:
    """(expression, resolved value) for every alignment attribute in the code."""
    clean = strip_comments(code)
    return [(m.group(1).strip(), _resolve(clean, m.group(1))) for m in _ALIGN_RE.finditer(clean)]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA aligned buffer behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: every alignment spec resolves to >= 4 bytes (meaningful
    # hardware alignment). Named constants are resolved through #define:
    # `#define ALIGN_SIZE 1` + `__aligned(ALIGN_SIZE)` is not DMA alignment.
    # The prompt asks for "alignment suitable for DMA", not a cache line, so
    # 4 is the floor; an unresolved name fails.
    aligns = _alignment_values(generated_code)
    align_sufficient = bool(aligns) and all(v is not None and v >= 4 for _e, v in aligns)
    details.append(
        CheckDetail(
            check_name="alignment_value_sufficient",
            passed=align_sufficient,
            expected="every __aligned(N) / aligned(N) resolves to N >= 4",
            actual=f"alignment: {aligns}" if aligns else "no alignment attribute found",
            check_type="constraint",
        )
    )

    # Check 2: Both source and destination buffers declared as static arrays
    has_src = scoped_contains(generated_code, 'src_buf', scope='code_only') or scoped_contains(generated_code, 'src', scope='code_only')
    has_dst = scoped_contains(generated_code, 'dst_buf', scope='code_only') or scoped_contains(generated_code, 'dst', scope='code_only')
    both_buffers = has_src and has_dst
    details.append(
        CheckDetail(
            check_name="both_src_dst_buffers_present",
            passed=both_buffers,
            expected="Both source and destination buffers declared",
            actual=f"src={has_src}, dst={has_dst}",
            check_type="constraint",
        )
    )

    # Check 3: dma_config before dma_start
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

    # Check 4: Semaphore used for completion synchronization
    has_sem = scoped_contains(generated_code, 'k_sem_take', scope='code_only') or scoped_contains(generated_code, 'K_SEM_DEFINE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="semaphore_synchronization",
            passed=has_sem,
            expected="Semaphore used to wait for DMA completion",
            actual="present" if has_sem else "missing — busy-wait or no sync",
            check_type="constraint",
        )
    )

    # Check 5: memcmp verification or success message
    has_verify = scoped_contains(generated_code, 'memcmp', scope='code_only') or scoped_contains(generated_code, 'Aligned DMA OK', scope='code_only')
    details.append(
        CheckDetail(
            check_name="buffer_verified_after_dma",
            passed=has_verify,
            expected="memcmp or success message verifies transfer",
            actual="present" if has_verify else "missing verification",
            check_type="constraint",
        )
    )

    # Check 7: Both src and dst buffers must have __aligned attribute
    # LLM failure: aligning only dst, leaving src unaligned
    aligned_buf_lines = [
        line for line in strip_comments(generated_code).splitlines()
        if _ALIGN_RE.search(line) and re.search(r'(?:buf|buffer|src|dst)', line, re.IGNORECASE)
    ]
    aligned_buf_count = len(aligned_buf_lines)
    both_buffers_aligned = aligned_buf_count >= 2
    details.append(
        CheckDetail(
            check_name="both_buffers_aligned",
            passed=both_buffers_aligned,
            expected="Both src and dst buffer declarations include __aligned",
            actual=(
                f"{aligned_buf_count} buffer(s) with __aligned found — both present"
                if both_buffers_aligned
                else f"only {aligned_buf_count} buffer(s) with __aligned (need >= 2; likely missing src alignment)"
            ),
            check_type="constraint",
        )
    )

    # Check: alignment attribute on buffer declarations
    has_aligned = bool(re.search(r'__aligned\s*\(\s*(?:\d+|[A-Z_][A-Z0-9_]*)\s*\)', generated_code)) or \
                  bool(re.search(r'__attribute__\s*\(\s*\(\s*aligned', generated_code))
    details.append(
        CheckDetail(
            check_name="aligned_attribute_present",
            passed=has_aligned,
            expected="__aligned() or __attribute__((aligned)) on DMA buffers",
            actual="alignment attribute found" if has_aligned else "no alignment attribute — possible DMA corruption",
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
