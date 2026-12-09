"""Behavioral checks for I2C clock stretching timeout handling."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, function_bodies, resolve_define
from embedeval.check_utils import check_no_cross_platform_apis, has_output_call
from embedeval.check_utils import scoped_contains


_I2C_READ_APIS = {
    "i2c_read",
    "i2c_read_dt",
    "i2c_burst_read",
    "i2c_burst_read_dt",
    "i2c_write_read",
    "i2c_write_read_dt",
    "i2c_transfer",
    "i2c_transfer_dt",
}
_TIME_APIS = {
    "k_uptime_get",
    "k_uptime_get_32",
    "k_uptime_delta",
    "k_uptime_ticks",
    "k_cycle_get_32",
    "k_cycle_get_64",
    "sys_timepoint_expired",
    "sys_timepoint_timeout",
    "sys_clock_tick_get",
    "sys_clock_tick_get_32",
    "k_timer_status_get",
    "k_timer_remaining_get",
    "k_timer_remaining_ticks",
}


def _blank_strings(code: str) -> str:
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _loop_spans(code: str) -> list[tuple[int, int]]:
    """Every for/while/do loop *including* its header / do-while condition."""
    spans: list[tuple[int, int]] = []
    for m in re.finditer(r"\b(for|while)\s*\(|\bdo\b", code):
        pos = m.end()
        if m.group(1):
            depth = 1
            while pos < len(code) and depth:
                depth += {"(": 1, ")": -1}.get(code[pos], 0)
                pos += 1
        while pos < len(code) and code[pos].isspace():
            pos += 1
        if pos >= len(code) or code[pos] == ";":
            continue  # do-while tail or empty loop
        if code[pos] == "{":
            depth, end = 0, pos
            while end < len(code):
                depth += {"{": 1, "}": -1}.get(code[end], 0)
                if depth == 0:
                    break
                end += 1
        else:
            end = code.find(";", pos)
            end = len(code) if end == -1 else end
        if m.group(0) == "do":  # include the trailing while (...)
            semi = code.find(";", end)
            end = len(code) if semi == -1 else semi
        spans.append((m.start(), end))
    return spans


def _loop_reaches_both(code: str, first: set[str], second: set[str]) -> bool:
    """Some loop (header + body) reaches an API of each set, following helpers."""
    blanked = _blank_strings(blank_comments(code))
    bodies = dict(function_bodies(blanked))
    call = re.compile(r"\b(\w+)\s*\(")

    def reaches(text: str, targets: set[str], budget: int, seen: frozenset[str]) -> bool:
        for match in call.finditer(text):
            name = match.group(1)
            if name in targets:
                return True
            if budget > 0 and name in bodies and name not in seen:
                if reaches(bodies[name], targets, budget - 1, seen | {name}):
                    return True
        return False

    return any(
        reaches(blanked[s:e], first, 3, frozenset())
        and reaches(blanked[s:e], second, 3, frozenset())
        for s, e in _loop_spans(blanked)
    )


def _value(code: str, token: str) -> int | None:
    token = token.strip().rstrip("UuLl")
    if token.isdigit():
        return int(token)
    return resolve_define(code, token)


def _has_100ms(code: str) -> bool:
    """K_MSEC(100) (macros resolved), or 100 ms added to / compared with a
    clock reading on the same line (``k_uptime_get() - start >= 100``)."""
    text = _blank_strings(blank_comments(code))
    for arg in re.findall(r"\bK_MSEC\s*\(\s*(\w+)\s*\)", text):
        if _value(text, arg) == 100:
            return True
    time_line = re.compile(
        r"\b(?:" + "|".join(sorted(_TIME_APIS)) + r")\s*\(|deadline|elapsed|uptime",
        re.IGNORECASE,
    )
    right = re.compile(r"(?:[<>]=?|\+)\s*\(?\s*(\w+)")
    left = re.compile(r"(\w+)\s*\)?\s*(?:[<>]=?|\+)")
    for line in text.splitlines():
        if "->" in line or not time_line.search(line):
            continue
        tokens = right.findall(line) + left.findall(line)
        if any(_value(text, tok) == 100 for tok in tokens):
            return True
    return False

def _k_forever_used(code: str) -> bool:
    """True when K_FOREVER appears anywhere but as a K_TIMEOUT_EQ() operand."""
    code = re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), blank_comments(code)
    )
    for match in re.finditer(r"\bK_FOREVER\b", code):
        depth, pos = 0, match.start() - 1
        while pos >= 0:
            if code[pos] == ")":
                depth += 1
            elif code[pos] == "(":
                if depth == 0:
                    break
                depth -= 1
            elif code[pos] in ";{}" and depth == 0:
                pos = -1
                break
            pos -= 1
        callee = re.search(r"(\w+)\s*$", code[:pos]) if pos >= 0 else None
        if not (callee and callee.group(1) == "K_TIMEOUT_EQ"):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate I2C clock stretching behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Error handling on timeout (negative return value checked)
    has_error_check = (
        scoped_contains(generated_code, '< 0', scope='code_only')
        or scoped_contains(generated_code, '!= 0', scope='code_only')
        or scoped_contains(generated_code, 'ret ==', scope='code_only')
        or scoped_contains(generated_code, 'ETIMEDOUT', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="timeout_error_handled",
            passed=has_error_check,
            expected="Return value from i2c_read checked for error/timeout",
            actual="present" if has_error_check else "return value not checked",
            check_type="constraint",
        )
    )

    # Check 2: Not using K_FOREVER for timeout (dangerous with clock stretching)
    # Every K_FOREVER counts except an operand of K_TIMEOUT_EQ(): comparing a
    # timeout against K_FOREVER (to refuse it) is not using it as a timeout.
    has_k_forever = _k_forever_used(generated_code)
    details.append(
        CheckDetail(
            check_name="no_k_forever_timeout",
            passed=not has_k_forever,
            expected="Timeout must not be K_FOREVER — can hang bus with clock stretching",
            actual="safe" if not has_k_forever else "K_FOREVER used — dangerous for clock stretching devices",
            check_type="constraint",
        )
    )

    # Check 3: the retry loop is bounded by a deadline. i2c_read() takes no
    # timeout, so "timeout" means a loop that reads and also consults the
    # clock (uptime, a k_timepoint_t, a k_timer) — in its header or body.
    deadline_loop = _loop_reaches_both(generated_code, _I2C_READ_APIS, _TIME_APIS)
    details.append(
        CheckDetail(
            check_name="retry_loop_bounded_by_deadline",
            passed=deadline_loop,
            expected="A loop that calls i2c_read() and checks elapsed time / a deadline",
            actual="present" if deadline_loop else "no deadline check in the read loop",
            check_type="constraint",
        )
    )

    # Check 3b: the deadline is 100 ms
    deadline_100 = _has_100ms(generated_code)
    details.append(
        CheckDetail(
            check_name="deadline_is_100ms",
            passed=deadline_100,
            expected="100 ms deadline (K_MSEC(100), or 100 ms compared with elapsed time)",
            actual="present" if deadline_100 else "no 100 ms bound found",
            check_type="constraint",
        )
    )

    # Check 3c: -ETIMEDOUT is returned when the deadline passes
    code_only = _blank_strings(blank_comments(generated_code))
    returns_etimedout = bool(
        re.search(r"(?:\breturn\s*\(?|=)\s*-\s*ETIMEDOUT\b", code_only)
    )
    details.append(
        CheckDetail(
            check_name="returns_etimedout_on_deadline",
            passed=returns_etimedout,
            expected="-ETIMEDOUT returned (or assigned to the result) when the deadline passes",
            actual="present" if returns_etimedout else "missing",
            check_type="constraint",
        )
    )

    # Check 4: Sensor address 0x48 referenced
    has_sensor_addr = scoped_contains(generated_code, '0x48', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sensor_address_0x48",
            passed=has_sensor_addr,
            expected="Sensor I2C address 0x48 referenced",
            actual="present" if has_sensor_addr else "missing or wrong address",
            check_type="exact_match",
        )
    )

    # Check 5: Error message printed on failure
    has_error_print = (
        has_output_call(generated_code)
        and ("error" in generated_code.lower() or "fail" in generated_code.lower()
             or "timeout" in generated_code.lower())
    )
    details.append(
        CheckDetail(
            check_name="error_message_printed",
            passed=has_error_print,
            expected="Error message printed on I2C failure or timeout",
            actual="present" if has_error_print else "missing error output",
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
