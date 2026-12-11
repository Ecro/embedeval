"""Behavioral checks for producer-consumer threading."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, strip_comments
from embedeval.check_utils import scoped_contains


def _macro_args(code: str, macro: str) -> list[list[str]]:
    """Top-level arguments of every ``macro(...)`` invocation."""
    calls = []
    for match in re.finditer(rf"\b{macro}\s*\(", code):
        depth, i, start, args = 1, match.end(), match.end(), []
        while i < len(code) and depth:
            ch = code[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 1:
                args.append(code[start:i].strip())
                start = i + 1
            i += 1
        args.append(code[start : i - 1].strip())
        calls.append(args)
    return calls


def _int_value(code: str, token: str, depth: int = 0) -> int | None:
    """Integer value of a literal, a #define (any constant expression), or
    a Zephyr priority macro: K_PRIO_PREEMPT(n) is n, K_PRIO_COOP(n) is
    n - 16 (the default CONFIG_NUM_COOP_PRIORITIES)."""
    token = token.strip()
    if depth > 5 or not token:
        return None
    while token.startswith("(") and token.endswith(")"):
        token = token[1:-1].strip()
    prio = re.fullmatch(r"K_PRIO_(PREEMPT|COOP)\s*\((.*)\)", token, re.DOTALL)
    if prio:
        inner = _int_value(code, prio.group(2), depth + 1)
        if inner is None:
            return None
        return inner if prio.group(1) == "PREEMPT" else inner - 16
    if re.fullmatch(r"-?\d+[uU]?", token):
        return int(token.rstrip("uU"))
    if re.fullmatch(r"[A-Za-z_]\w*", token):
        body = re.search(
            rf"^\s*#\s*define\s+{token}\s+([^\n]+)", code, re.MULTILINE
        )
        return _int_value(code, body.group(1), depth + 1) if body else None
    return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate threading behavioral properties."""
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: Producer and consumer have different priorities
    # (LLM failure: same priority for both threads)
    # Arguments are resolved through #define: STACK_SIZE / PRODUCER_PRIORITY
    # macros are the normal way to write this and used to fail a \d+ regex.
    priority_matches = [
        str(v)
        for args in _macro_args(stripped, "K_THREAD_DEFINE")
        if len(args) >= 7 and (v := _int_value(stripped, args[6])) is not None
    ]
    if len(priority_matches) < 2:
        priority_matches = [
            str(v)
            for tok in re.findall(r"\.prio\s*=\s*(\w+)|priority\s*[=,]\s*(\w+)", stripped)
            if (v := _int_value(stripped, tok[0] or tok[1])) is not None
        ]
    different_prio = (
        len(priority_matches) >= 2
        and len(set(priority_matches)) >= 2
    )
    details.append(
        CheckDetail(
            check_name="different_thread_priorities",
            passed=different_prio,
            expected="Producer and consumer have different priorities",
            actual=f"priorities: {priority_matches}",
            check_type="constraint",
        )
    )

    # Check 2: Producer sleeps between sends (not busy-loop)
    # (LLM failure: tight loop without sleep burns CPU)
    has_put = "k_msgq_put" in stripped
    has_sleep_near_put = False
    if has_put:
        put_pos = stripped.find("k_msgq_put")
        # Look for k_sleep within 300 chars after put
        nearby = stripped[put_pos : put_pos + 300]
        has_sleep_near_put = "k_sleep" in nearby or "k_msleep" in nearby
    details.append(
        CheckDetail(
            check_name="producer_sleeps_between_sends",
            passed=has_sleep_near_put,
            expected="Producer calls k_sleep between sends",
            actual="present" if has_sleep_near_put else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Consumer uses blocking get (K_FOREVER or timeout)
    has_blocking_get = (
        "K_FOREVER" in stripped and "k_msgq_get" in stripped
    ) or (
        "K_MSEC" in stripped and "k_msgq_get" in stripped
    )
    details.append(
        CheckDetail(
            check_name="consumer_blocking_get",
            passed=has_blocking_get,
            expected="Consumer uses blocking k_msgq_get (K_FOREVER or timeout)",
            actual="present" if has_blocking_get else "missing or K_NO_WAIT",
            check_type="constraint",
        )
    )

    # Check 4: Message struct defined with data field
    has_struct = scoped_contains(generated_code, 'struct', scope='code_only')
    has_data_field = bool(
        re.search(
            r"(?:u?int\d*_t|int|char|float|double|size_t|bool)\s+\w+",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="message_struct_with_data",
            passed=has_struct and has_data_field,
            expected="Message struct with typed data field",
            actual=f"struct={has_struct}, field={has_data_field}",
            check_type="exact_match",
        )
    )

    # Check 5: Queue capacity > 0
    msgq = [args for args in _macro_args(stripped, "K_MSGQ_DEFINE") if len(args) >= 3]
    capacity = _int_value(stripped, msgq[0][2]) if msgq else None
    capacity_ok = capacity is not None and capacity > 0
    details.append(
        CheckDetail(
            check_name="queue_capacity_positive",
            passed=capacity_ok,
            expected="Message queue capacity > 0",
            actual=f"capacity={capacity}" if msgq else "not found",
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
