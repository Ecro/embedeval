"""Behavioral checks for DMA transfer abort and error recovery."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    api_called_repeatedly,
    check_no_cross_platform_apis,
    ordered_in_call_flow,
    reached_in_same_loop,
    strip_comments,
)
from embedeval.check_utils import scoped_contains


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA abort/recovery behavioral properties and domain invariants."""
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: dma_stop called (the key abort API — LLM must know this)
    has_dma_stop = "dma_stop" in stripped
    details.append(
        CheckDetail(
            check_name="dma_stop_called",
            passed=has_dma_stop,
            expected="dma_stop() called to abort in-progress transfer",
            actual="present" if has_dma_stop else "missing — no abort mechanism",
            check_type="exact_match",
        )
    )

    # Check 2: dma_config called after dma_stop (reconfigure before retry)
    # A dma_config() *call* must run after dma_stop(): later in the call
    # flow, or in the same retry loop (configured at the top, aborted at
    # the bottom, reconfigured on the next pass). The old text search
    # matched `struct dma_config`, `setup_dma_config` and printk strings,
    # and missed a stop helper defined below the code that reconfigures.
    stop_apis = ["dma_stop"]
    config_apis = ["dma_config"]
    config_after_stop = ordered_in_call_flow(
        generated_code, stop_apis, config_apis, second_anywhere_after=True
    ) or reached_in_same_loop(generated_code, stop_apis, config_apis)
    details.append(
        CheckDetail(
            check_name="dma_config_after_stop",
            passed=config_after_stop,
            expected="dma_config() called after dma_stop() to reconfigure channel",
            actual="correct order"
            if config_after_stop
            else "missing reconfiguration after stop",
            check_type="constraint",
        )
    )

    # Check 3: Timeout mechanism present (k_sem_take with timeout OR k_poll OR timer)
    has_sem_timeout = bool(
        re.search(
            r"k_sem_take\s*\([^)]*K_MSEC|k_sem_take\s*\([^)]*K_SECONDS",
            generated_code,
        )
    )
    has_k_poll = scoped_contains(generated_code, 'k_poll', scope='code_only')
    has_timer = scoped_contains(generated_code, 'k_timer', scope='code_only')
    has_timeout = has_sem_timeout or has_k_poll or has_timer
    details.append(
        CheckDetail(
            check_name="timeout_mechanism_present",
            passed=has_timeout,
            expected="Timeout mechanism (k_sem_take with timeout, k_poll, or k_timer)",
            actual="present" if has_timeout else "missing — no timeout detection",
            check_type="constraint",
        )
    )

    # Check 4: Error/status checked in DMA callback or after operations
    has_status_check = bool(
        re.search(
            r"status\s*[!=<>]|status\s*==|err\s*[!=<>]|ret\s*[!=<>]|< 0",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="error_status_checked",
            passed=has_status_check,
            expected="Error/status checked after DMA operations or in callback",
            actual="present" if has_status_check else "missing — no error handling",
            check_type="constraint",
        )
    )

    # Check 5: Statistics tracking (counter variables for completions/timeouts)
    has_counter = bool(
        re.search(
            r"completion_count|timeout_count|abort_count|completions|timeouts|stats|"
            r"success_count|fail_count|retry_count|count\s*\+\+|count\s*\+=",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="statistics_tracking",
            passed=has_counter,
            expected="Transfer statistics tracked (completion/timeout/abort counts)",
            actual="present" if has_counter else "missing — no statistics tracking",
            check_type="constraint",
        )
    )

    # Check 6: dma_start can run again after an abort (initial + retry).
    # A control-flow property: a retry loop around a dma_setup_and_start()
    # helper restarts the channel with a single dma_start( spelling, while
    # two spellings on a path that runs once do not. Counting tokens got both
    # wrong.
    has_restart = api_called_repeatedly(generated_code, "dma_start")
    details.append(
        CheckDetail(
            check_name="dma_start_called_twice",
            passed=has_restart,
            expected=(
                "dma_start() reachable more than once (retry loop, helper "
                "called on retry, or separate initial + retry calls)"
            ),
            actual="restart path present"
            if has_restart
            else "dma_start runs at most once — no retry after abort",
            check_type="constraint",
        )
    )

    # Check 7: Transfer size of 256 bytes
    has_256 = bool(re.search(r"256|0x100", generated_code))
    details.append(
        CheckDetail(
            check_name="transfer_size_256",
            passed=has_256,
            expected="Transfer size of 256 bytes as specified",
            actual="present" if has_256 else "missing — wrong transfer size",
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
