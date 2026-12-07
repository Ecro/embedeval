"""Behavioral checks for I2C bus scan."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import function_bodies
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


_OUTPUT_CALL = re.compile(r"\b(?:printk|printf|LOG_INF|LOG_WRN|LOG_ERR|LOG_DBG)\s*\(")


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _balanced(code: str, open_pos: int, open_ch: str, close_ch: str) -> int:
    """Offset of the bracket closing the one at ``open_pos`` (or len(code))."""
    depth = 0
    for i in range(open_pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _output_args(code: str, start: int = 0, end: int | None = None) -> list[str]:
    """Argument text of every output call between ``start`` and ``end``."""
    args = []
    for match in _OUTPUT_CALL.finditer(code, start, len(code) if end is None else end):
        args.append(code[match.end() : _balanced(code, match.end() - 1, "(", ")")])
    return args


def _count_printed_after_scan(code: str) -> bool:
    """True when a counter bumped in the probe loop is printed after it."""
    for loop in re.finditer(r"\b(?:for|while)\s*\(", code):
        header_end = _balanced(code, loop.end() - 1, "(", ")")
        brace = header_end + 1
        while brace < len(code) and code[brace].isspace():
            brace += 1
        if brace >= len(code) or code[brace] != "{":
            continue
        body_end = _balanced(code, brace, "{", "}")
        body = code[brace:body_end]
        if not re.search(r"\bi2c_(?:write|read|transfer|write_read)\s*\(", body):
            continue
        counters = set(re.findall(r"\b(\w+)\s*(?:\+\+|\+=\s*1\b)", body))
        counters |= set(re.findall(r"\+\+\s*(\w+)", body))
        for var in counters:
            word = re.compile(rf"\b{re.escape(var)}\b")
            if any(word.search(a) for a in _output_args(code, body_end)):
                return True
            # Scan helper returning the count: its caller prints the result.
            func = None
            for name, fbody in function_bodies(code):
                if body in fbody:
                    func = name
            if func and re.search(rf"\breturn\s+{re.escape(var)}\s*;", code[body_end:]):
                holders = set(re.findall(rf"\b(\w+)\s*=\s*{re.escape(func)}\s*\(", code))
                for args in _output_args(code):
                    if re.search(rf"\b{re.escape(func)}\s*\(", args) or any(
                        re.search(rf"\b{re.escape(h)}\b", args) for h in holders
                    ):
                        return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate I2C bus scan behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: device_is_ready() before scan loop
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    loop_match = re.search(r'\bfor\s*\(', generated_code)
    loop_pos = loop_match.start() if loop_match else -1
    ready_pos = find_in_code(generated_code, "device_is_ready")
    order_ok = (
        has_ready
        and ready_pos != -1
        and loop_pos != -1
        and ready_pos < loop_pos
    )
    details.append(
        CheckDetail(
            check_name="ready_check_before_scan",
            passed=order_ok,
            expected="device_is_ready() before scan loop",
            actual="correct order" if order_ok else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Reserved low addresses (0x00-0x07) not scanned
    # Scan must start at 0x08 or higher — catch patterns like addr = 0; addr < 0x78
    starts_at_zero = bool(
        re.search(r"=\s*0[xX]?0*[0-7]\b", generated_code)
        and not re.search(r"=\s*0[xX]0*8", generated_code)
        and re.search(r"for.*addr.*=.*0[^x]|for.*=\s*0\b", generated_code)
    )
    # Positive check: lower bound is 0x08 or a named constant near it
    has_valid_lower = bool(
        re.search(r"0[xX]0*8", generated_code)
        or scoped_contains(generated_code, 'SCAN_ADDR_MIN', scope='code_only')
        or scoped_contains(generated_code, 'ADDR_MIN', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reserved_low_addresses_skipped",
            passed=has_valid_lower and not starts_at_zero,
            expected="Scan starts at 0x08, skipping reserved 0x00-0x07",
            actual="correct" if (has_valid_lower and not starts_at_zero) else "scanning reserved range",
            check_type="constraint",
        )
    )

    # Check 3: Reserved high addresses (0x78-0x7F) not scanned
    has_valid_upper = bool(
        re.search(r"0[xX]7[Ff]|0[xX]77", generated_code)
        or scoped_contains(generated_code, 'SCAN_ADDR_MAX', scope='code_only')
        or scoped_contains(generated_code, 'ADDR_MAX', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="reserved_high_addresses_skipped",
            passed=has_valid_upper,
            expected="Scan ends at 0x77, skipping reserved 0x78-0x7F",
            actual="present" if has_valid_upper else "missing - may scan reserved range",
            check_type="constraint",
        )
    )

    # Check 4: ACK check distinguishes found from not-found
    has_ack_check = (
        scoped_contains(generated_code, '== 0', scope='code_only')
        or scoped_contains(generated_code, 'ret == 0', scope='code_only')
        or scoped_contains(generated_code, '!ret', scope='code_only')
        or scoped_contains(generated_code, 'rc == 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="ack_check_on_probe",
            passed=has_ack_check,
            expected="Return value == 0 used to detect device ACK",
            actual="present" if has_ack_check else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Found device count reported
    # A counter incremented inside the scan loop must be passed to an output
    # call (printk/printf/LOG_*) after that loop -- or returned by the scan
    # function and printed by its caller. The old check (any "found|count|
    # device" text plus any printk) failed printf and passed answers that
    # never printed the total.
    has_count = _count_printed_after_scan(_blank_noise(generated_code))
    details.append(
        CheckDetail(
            check_name="found_count_reported",
            passed=has_count,
            expected="Number of found devices printed after scan",
            actual="present" if has_count else "missing",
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
