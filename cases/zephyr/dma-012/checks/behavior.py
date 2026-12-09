"""Behavioral checks for dma-010."""

from embedeval.models import CheckDetail
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import scoped_contains


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    has_device_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_device_ready,
            expected="device_is_ready() called before using DMA device",
            actual="present" if has_device_ready else "missing",
            check_type="constraint",
        )
    )

    has_completion_wait = (
        scoped_contains(generated_code, 'dma_done', scope='code_only')
        or scoped_contains(generated_code, 'dma_callback', scope='code_only')
        or scoped_contains(generated_code, 'k_sem', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="wait_for_completion",
            passed=has_completion_wait,
            expected="DMA completion signaled via callback / semaphore / done flag",
            actual="present" if has_completion_wait else "missing — fire-and-forget",
            check_type="constraint",
        )
    )

    # Safety: the source is flushed before dma_start() (prompt requirement 4)
    flush_apis = [
        "sys_cache_data_flush_range", "sys_cache_data_flush_and_invd_range",
        "sys_cache_data_flush_all", "sys_cache_data_flush_and_invd_all",
        "arch_dcache_flush_range", "arch_dcache_flush_and_invd_range",
        "arch_dcache_flush_all", "arch_dcache_flush_and_invd_all",
        "sys_cache_flush", "SCB_CleanDCache_by_Addr", "SCB_CleanDCache",
        "SCB_CleanInvalidateDCache_by_Addr", "SCB_CleanInvalidateDCache",
    ]
    flush_first = ordered_in_call_flow(generated_code, flush_apis, ["dma_start"])
    details.append(CheckDetail(
        check_name="cache_flush_before_dma_start",
        passed=flush_first,
        expected="data cache flushed for the source before dma_start()",
        actual="flush precedes start" if flush_first else "no flush before dma_start",
        check_type="constraint",
    ))

    return details
