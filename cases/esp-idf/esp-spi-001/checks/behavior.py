"""Behavioral checks for ESP-IDF SPI master half-duplex write."""
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies, strip_string_literals

import re


def result_checked(code: str, api: str, depth: int = 2) -> bool:
    """True when some call of ``api`` has its esp_err_t result checked.

    Accepts ESP_ERROR_CHECK*/ESP_*_ON_ERROR wrappers, a call inside an ``if``
    condition, ``var = api(...)`` followed by a test of ``var``, and a helper
    that returns the result (``return api(...)`` or ``return var``) to a caller
    that checks it -- followed up to ``depth`` helper levels. A bare call
    statement, or one cast to (void), is not a check.
    """
    bodies = function_bodies(strip_string_literals(code))

    def checked(name: str, budget: int) -> bool:
        for fname, body in bodies:
            for m in re.finditer(rf"\b{re.escape(name)}\s*\(", body):
                pre = re.split(r"[;{}]", body[: m.start()])[-1]
                if re.search(r"\bESP_\w*(?:ERROR_CHECK|ON_ERROR)\w*\s*\(\s*$", pre):
                    return True
                if re.search(r"\b(?:if|while)\s*\(", pre):
                    return True
                assign = re.search(r"(\w+)\s*=\s*$", pre)
                rest = body[m.end():]
                if assign:
                    var = re.escape(assign.group(1))
                    tested = (
                        rf"\b{var}\s*(?:!=|==)|(?:!=|==)\s*{var}\b"
                        rf"|\bif\s*\(\s*!?\s*{var}\s*\)"
                        rf"|\bESP_\w*(?:ERROR_CHECK|ON_ERROR)\w*\s*\(\s*{var}\b"
                    )
                    if re.search(tested, rest):
                        return True
                    if re.search(rf"\breturn\s+{var}\s*;", rest) and budget > 0:
                        if checked(fname, budget - 1):
                            return True
                elif re.search(r"\breturn\s*$", pre) and budget > 0:
                    if checked(fname, budget - 1):
                        return True
        return False

    return checked(api, depth)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Check 1: spi_bus_initialize error checked
    init_pos = find_in_code(generated_code, "spi_bus_initialize")
    post_init = generated_code[init_pos:init_pos + 300] if init_pos != -1 else ""
    has_init_check = "ESP_OK" in post_init or "!= ESP_OK" in post_init or "ret" in post_init
    details.append(CheckDetail(
        check_name="spi_bus_initialize_error_checked",
        passed=has_init_check,
        expected="spi_bus_initialize() return value checked",
        actual="present" if has_init_check else "missing",
        check_type="constraint",
    ))

    # Check 2: spi_device_interface_config_t struct used
    has_dev_cfg = scoped_contains(generated_code, 'spi_device_interface_config_t', scope='code_only')
    details.append(CheckDetail(
        check_name="spi_device_interface_config_struct",
        passed=has_dev_cfg,
        expected="spi_device_interface_config_t for device configuration",
        actual="present" if has_dev_cfg else "missing",
        check_type="constraint",
    ))

    # Check 3: spi_transaction_t used (not raw buffer transfer)
    has_transaction = scoped_contains(generated_code, 'spi_transaction_t', scope='code_only')
    details.append(CheckDetail(
        check_name="spi_transaction_struct",
        passed=has_transaction,
        expected="spi_transaction_t struct for transfer description",
        actual="present" if has_transaction else "missing",
        check_type="constraint",
    ))

    # Check 4: spi_device_transmit error checked
    # The call may live in a helper that returns its esp_err_t to the caller
    # (``return spi_device_transmit(...)``); the caller's test counts.
    has_tx_check = result_checked(generated_code, "spi_device_transmit")
    details.append(CheckDetail(
        check_name="spi_device_transmit_error_checked",
        passed=has_tx_check,
        expected="spi_device_transmit() return value checked",
        actual="present" if has_tx_check else "missing",
        check_type="constraint",
    ))

    # Check 5: SPI_DMA_CH_AUTO or explicit DMA channel used
    has_dma = scoped_contains(generated_code, 'SPI_DMA_CH_AUTO', scope='code_only') or scoped_contains(generated_code, 'SPI_DMA_DISABLED', scope='code_only')
    details.append(CheckDetail(
        check_name="dma_channel_specified",
        passed=has_dma,
        expected="DMA channel specified (SPI_DMA_CH_AUTO or SPI_DMA_DISABLED)",
        actual="present" if has_dma else "missing (DMA parameter required for spi_bus_initialize)",
        check_type="constraint",
    ))

    # Check 6: No Arduino SPI APIs
    arduino_apis = ["SPI.begin", "SPI.transfer", "SPI.end"]
    found_arduino = [api for api in arduino_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_arduino_spi_apis",
        passed=not found_arduino,
        expected="No Arduino SPI APIs",
        actual="clean" if not found_arduino else f"found: {found_arduino}",
        check_type="hallucination",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "FreeRTOS"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
