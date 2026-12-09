"""Behavioral checks for ESP-IDF SPI master half-duplex write."""
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments, function_bodies, strip_string_literals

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
                    # a test after the variable is reassigned checks another call
                    reassigned = re.search(rf"\b{var}\s*=(?!=)", rest)
                    if reassigned:
                        rest = rest[: reassigned.start()]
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


def _balanced(text: str, open_pos: int, open_ch: str = "(", close_ch: str = ")") -> int:
    """Index just past the bracket matching the one at ``open_pos``."""
    depth = 0
    for i in range(open_pos, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _statement_after(text: str, pos: int) -> str:
    """The statement starting at ``pos``: a ``{...}`` block or up to ``;``."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        return text[pos:_balanced(text, pos, "{", "}")]
    end = text.find(";", pos)
    return text[pos:] if end == -1 else text[pos:end + 1]


def failure_path_reaches(code: str, api: str, cleanup: list[str], depth: int = 2) -> bool:
    """True when the failure path of some ``api`` call reaches a ``cleanup`` call.

    The failure path is the branch that tests the call's result (``if (api(..)
    != ESP_OK)`` or ``ret = api(..); if (ret != ESP_OK)``), a ``goto`` target
    taken from it (or from ESP_GOTO_ON_ERROR), and, when the call sits in a
    helper that hands its esp_err_t back (``return api(..)``, ``return ret``,
    ESP_RETURN_ON_ERROR), the caller's failure path for that helper. Calls into
    the file's own helpers are followed. ESP_ERROR_CHECK aborts the program,
    which releases everything, so it counts as handled.
    """
    text = strip_string_literals(blank_comments(code))
    bodies = function_bodies(text)
    by_name = dict(bodies)
    cleanup_re = re.compile(r"\b(?:" + "|".join(map(re.escape, cleanup)) + r")\s*\(")

    def reaches(chunk: str, budget: int, seen: frozenset[str]) -> bool:
        if cleanup_re.search(chunk):
            return True
        for name in re.findall(r"\b(\w+)\s*\(", chunk):
            if budget > 0 and name in by_name and name not in seen:
                if reaches(by_name[name], budget - 1, seen | {name}):
                    return True
        return False

    def path_ok(body: str, branch: str) -> bool:
        if reaches(branch, 2, frozenset()):
            return True
        for label in re.findall(r"\bgoto\s+(\w+)\s*;", branch):
            m = re.search(rf"^\s*{re.escape(label)}\s*:", body, re.MULTILINE)
            if m and reaches(body[m.end():], 2, frozenset()):
                return True
        return False

    def site_ok(fname: str, body: str, name: str, budget: int) -> bool:
        for m in re.finditer(rf"\b{re.escape(name)}\s*\(", body):
            call_end = _balanced(body, body.find("(", m.start()))
            pre = re.split(r"[;{}]", body[: m.start()])[-1]
            if re.search(r"\bESP_ERROR_CHECK\w*\s*\(\s*$", pre):
                return True
            goto = re.search(r"\bESP_GOTO_ON_\w*\s*\(\s*$", pre)
            if goto:
                args = body[call_end:_balanced(body, body.rfind("(", 0, m.start()))]
                label = re.match(r"\s*,\s*(\w+)", args)
                if label and path_ok(body, f"goto {label.group(1)};"):
                    return True
                continue
            propagates = bool(re.search(r"\b(?:return|ESP_RETURN_ON_\w*\s*\()\s*$", pre))
            in_if = re.search(r"\bif\s*\(", pre)
            if in_if:
                if_open = m.start() - len(pre) + in_if.end() - 1
                if path_ok(body, _statement_after(body, _balanced(body, if_open))):
                    return True
                continue
            assign = re.search(r"(\w+)\s*=\s*$", pre)
            if assign:
                var = re.escape(assign.group(1))
                rest = body[call_end:]
                reassigned = re.search(rf"\b{var}\s*=(?!=)", rest)
                if reassigned:
                    rest = rest[: reassigned.start()]
                if re.search(rf"\bESP_ERROR_CHECK\w*\s*\(\s*{var}\b", rest):
                    return True
                for g in re.finditer(rf"\bESP_GOTO_ON_\w*\s*\(\s*{var}\s*,\s*(\w+)", rest):
                    if path_ok(body, f"goto {g.group(1)};"):
                        return True
                for cm in re.finditer(r"\bif\s*\(", rest):
                    close = _balanced(rest, cm.end() - 1)
                    if re.search(rf"\b{var}\b", rest[cm.end():close]):
                        if path_ok(body, _statement_after(rest, close)):
                            return True
                        break
                if re.search(rf"\b(?:return\s+|ESP_RETURN_ON_\w*\s*\(\s*){var}\b", rest):
                    propagates = True
            if propagates and budget > 0:
                for caller, cbody in bodies:
                    if caller != fname and site_ok(caller, cbody, fname, budget - 1):
                        return True
        return False

    return any(site_ok(fname, body, api, depth) for fname, body in bodies)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Check 1: spi_bus_initialize / spi_bus_add_device results checked
    # ("Handle all error return values with esp_err_t checks").
    for api in ("spi_bus_initialize", "spi_bus_add_device"):
        ok = result_checked(generated_code, api)
        details.append(CheckDetail(
            check_name=f"{api}_error_checked",
            passed=ok,
            expected=f"{api}() return value checked",
            actual="present" if ok else "missing (result ignored)",
            check_type="constraint",
        ))

    # Check 1b: a failed spi_bus_add_device must not leak the initialised bus:
    # its failure path frees the bus (directly, through a goto cleanup label or
    # a helper, or in the caller of a helper that returns the error).
    freed = failure_path_reaches(generated_code, "spi_bus_add_device", ["spi_bus_free"])
    details.append(CheckDetail(
        check_name="bus_freed_when_add_device_fails",
        passed=freed,
        expected="spi_bus_free() on the spi_bus_add_device() failure path",
        actual="present" if freed else "missing (bus left initialised on error)",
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
