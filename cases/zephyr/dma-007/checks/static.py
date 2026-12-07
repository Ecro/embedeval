"""Static analysis checks for DMA channel priority configuration."""

from embedeval.models import CheckDetail
from embedeval.check_utils import api_called_repeatedly
from embedeval.check_utils import scoped_contains


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA channel priority code structure and required elements."""
    details: list[CheckDetail] = []

    # Check 1: DMA header included
    has_dma_h = scoped_contains(generated_code, 'zephyr/drivers/dma.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_header_included",
            passed=has_dma_h,
            expected="zephyr/drivers/dma.h included",
            actual="present" if has_dma_h else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: channel_priority field used
    has_priority = scoped_contains(generated_code, 'channel_priority', scope='code_only')
    details.append(
        CheckDetail(
            check_name="channel_priority_field_used",
            passed=has_priority,
            expected="channel_priority field set in dma_config struct",
            actual="present" if has_priority else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: Two dma_config calls (one per channel)
    # Call flow, not spelling: one dma_config() inside a per-channel setup
    # helper that main() calls twice configures both channels.
    has_two_configs = api_called_repeatedly(generated_code, "dma_config")
    details.append(
        CheckDetail(
            check_name="two_dma_config_calls",
            passed=has_two_configs,
            expected="dma_config() called at least twice (one per channel)",
            actual="reached twice" if has_two_configs else "reached once or never",
            check_type="constraint",
        )
    )

    # Check 4: Two dma_start calls
    has_two_starts = api_called_repeatedly(generated_code, "dma_start")
    details.append(
        CheckDetail(
            check_name="two_dma_start_calls",
            passed=has_two_starts,
            expected="dma_start() called at least twice (one per channel)",
            actual="reached twice" if has_two_starts else "reached once or never",
            check_type="constraint",
        )
    )

    # Check 5: DEVICE_DT_GET present
    has_dev_get = scoped_contains(generated_code, 'DEVICE_DT_GET', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_dt_get_present",
            passed=has_dev_get,
            expected="DEVICE_DT_GET used to obtain DMA device",
            actual="present" if has_dev_get else "missing",
            check_type="exact_match",
        )
    )

    return details
