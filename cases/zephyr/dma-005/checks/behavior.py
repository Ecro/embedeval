"""Behavioral checks for DMA with cache coherency."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA cache coherency behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Cache flush on source before DMA start
    flush_pos = find_in_code(generated_code, "sys_cache_data_flush_range")
    start_pos = find_in_code(generated_code, "dma_start(")
    flush_before_start = (
        flush_pos != -1
        and start_pos != -1
        and flush_pos < start_pos
    )
    details.append(
        CheckDetail(
            check_name="flush_before_dma_start",
            passed=flush_before_start,
            expected="sys_cache_data_flush_range() called before dma_start()",
            actual="correct order" if flush_before_start else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Cache invalidate on destination before DMA start (pre-invalidate)
    # Find the FIRST occurrence of invd_range; it should appear before dma_start
    # flush_and_invd also invalidates: it writes back dirty lines first, which
    # keeps a later eviction from overwriting what the DMA wrote
    invd_hits = [
        pos
        for api in ("sys_cache_data_invd_range", "sys_cache_data_flush_and_invd_range")
        if (pos := find_in_code(generated_code, api)) != -1
    ]
    invd_pos_first = min(invd_hits) if invd_hits else -1
    pre_invd_ok = (
        invd_pos_first != -1
        and start_pos != -1
        and invd_pos_first < start_pos
    )
    details.append(
        CheckDetail(
            check_name="pre_invalidate_dst_before_dma",
            passed=pre_invd_ok,
            expected="sys_cache_data_invd_range() on dst before dma_start() to clear stale lines",
            actual="correct order" if pre_invd_ok else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 3: Cache invalidate on destination AFTER DMA completes (post-invalidate)
    # There should be a second invd_range call after the semaphore take
    sem_take_pos = find_in_code(generated_code, "k_sem_take")
    invd_pos_second = generated_code.rfind("sys_cache_data_invd_range")
    post_invd_ok = (
        invd_pos_second != -1
        and sem_take_pos != -1
        and invd_pos_second > sem_take_pos
    )
    details.append(
        CheckDetail(
            check_name="post_invalidate_dst_after_dma",
            passed=post_invd_ok,
            expected="sys_cache_data_invd_range() on dst after DMA completion for CPU read",
            actual="correct order" if post_invd_ok else "missing or wrong order - CPU may read stale data",
            check_type="constraint",
        )
    )

    # Check 4: dma_config before dma_start
    config_pos = find_in_code(generated_code, "dma_config(")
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

    # Check 5: Buffer alignment specified for destination
    has_aligned = scoped_contains(generated_code, '__aligned', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dst_buffer_cache_line_aligned",
            passed=has_aligned,
            expected="Destination buffer aligned to cache line size with __aligned()",
            actual="present" if has_aligned else "missing - unaligned buffer may cause partial cache line issues",
            check_type="constraint",
        )
    )

    # Check 6: Completion synchronization and verification
    has_sync = scoped_contains(generated_code, 'k_sem_take', scope='code_only')
    has_verify = scoped_contains(generated_code, 'memcmp', scope='code_only') or scoped_contains(generated_code, 'DMA verify', scope='code_only') or scoped_contains(generated_code, 'DMA OK', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sync_and_verify",
            passed=has_sync and has_verify,
            expected="Completion semaphore wait and memcmp verification",
            actual=f"sync={has_sync}, verify={has_verify}",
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
