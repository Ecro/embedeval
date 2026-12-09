"""Behavioral checks for UART echo application."""

import re

from embedeval.check_utils import blank_comments

# Conditions that are true when uart_poll_in() FAILED (no byte read).
_FAIL_COND = re.compile(
    r"^\s*(?:(?P<a>{x})\s*(?:!=\s*0|<\s*0|==\s*-\s*1|==\s*-\s*E\w+)"
    r"|0\s*!=\s*(?P<b>{x})|(?P<c>{x}))\s*$"
)


def _echo_on_failure(code: str) -> bool:
    """uart_poll_out() runs in a branch taken when uart_poll_in() failed."""
    clean = blank_comments(code)
    clean = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', clean)
    results = {r"uart_poll_in\s*\([^()]*\)"}
    for m in re.finditer(r"\b(\w+)\s*=\s*uart_poll_in\s*\(", clean):
        results.add(rf"\b{m.group(1)}\b")
    for m in re.finditer(r"\bif\s*\(", clean):
        depth, i = 1, m.end()
        while i < len(clean) and depth:
            depth += {"(": 1, ")": -1}.get(clean[i], 0)
            i += 1
        cond = clean[m.end() : i - 1]
        cond = re.sub(r"^\s*\((.*)\)\s*$", r"\1", cond)
        failure = any(
            re.match(_FAIL_COND.pattern.format(x=r), cond) for r in results
        )
        if not failure:
            continue
        rest = clean[i:].lstrip()
        start = len(clean) - len(rest)
        if rest.startswith("{"):
            depth = 0
            for k in range(start, len(clean)):
                depth += {"{": 1, "}": -1}.get(clean[k], 0)
                if depth == 0:
                    break
            branch = clean[start:k]
        else:
            branch = rest.split(";", 1)[0]
        if re.search(r"\buart_poll_out\s*\(", branch):
            return True
    return False

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate UART echo behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Device ready check before UART operations (AI failure: missing this)
    has_ready_check = any(
        p in generated_code
        for p in ["device_is_ready", "uart_is_ready"]
    )
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready_check,
            expected="device_is_ready() called before UART operations",
            actual="present" if has_ready_check else "missing",
            check_type="constraint",
        )
    )

    # Check 2: uart_poll_in return value checked (only echo on success)
    # AI failure pattern: calling uart_poll_out unconditionally without checking return
    poll_in_pos = find_in_code(generated_code, "uart_poll_in")
    poll_out_pos = find_in_code(generated_code, "uart_poll_out")
    # Check that poll_in result is used in a conditional (== 0, != -1, >= 0, etc.)
    has_conditional_echo = (
        poll_in_pos != -1
        and poll_out_pos != -1
        and any(
            p in generated_code
            for p in ["== 0", "!= -1", ">= 0", "if (uart_poll_in", "if(!uart_poll_in", "if (!uart_poll_in"]
        )
    )
    details.append(
        CheckDetail(
            check_name="poll_in_return_checked",
            passed=has_conditional_echo,
            expected="uart_poll_in return value checked before echoing",
            actual="checked" if has_conditional_echo else "unchecked or missing",
            check_type="constraint",
        )
    )

    # Check 3: Main loop present (while(1) or for(;;))
    has_loop = any(p in generated_code for p in ["while (1)", "while(1)", "for (;;)", "for(;;)"])
    details.append(
        CheckDetail(
            check_name="infinite_loop_present",
            passed=has_loop,
            expected="Infinite loop for continuous echo (while(1) or for(;;))",
            actual="present" if has_loop else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: No blocking sleep inside poll loop (AI failure: sleeping in tight poll loop
    # with a long delay defeats the purpose of poll-based echo)
    # Warn if k_msleep with large value appears — heuristic check
    has_long_sleep = scoped_contains(generated_code, 'k_msleep(1000', scope='code_only') or scoped_contains(generated_code, 'k_sleep(K_SECONDS', scope='code_only')
    details.append(
        CheckDetail(
            check_name="no_long_sleep_in_poll_loop",
            passed=not has_long_sleep,
            expected="No long blocking sleep inside poll loop",
            actual="long sleep found" if has_long_sleep else "no long sleep",
            check_type="constraint",
        )
    )

    # Check 5: No ISR callback used for simple poll implementation
    # (uart_irq_rx_enable is valid but the prompt asks for poll — penalise if both
    # poll API and IRQ are mixed, which is a common confusion pattern)
    has_poll_in = scoped_contains(generated_code, 'uart_poll_in', scope='code_only')
    has_irq_rx = scoped_contains(generated_code, 'uart_irq_rx_enable', scope='code_only')
    no_mixed_api = not (has_poll_in and has_irq_rx)
    details.append(
        CheckDetail(
            check_name="no_mixed_poll_and_irq_api",
            passed=no_mixed_api,
            expected="Uses poll API consistently, not mixed with IRQ API",
            actual="API consistent" if no_mixed_api else "mixed poll+IRQ API",
            check_type="constraint",
        )
    )

    # Check 6: Echo uses same byte read (not a hardcoded value)
    # Heuristic: uart_poll_out must appear after uart_poll_in in the same scope
    echo_order_ok = poll_in_pos != -1 and poll_out_pos != -1 and poll_in_pos < poll_out_pos
    details.append(
        CheckDetail(
            check_name="echo_order_correct",
            passed=echo_order_ok,
            expected="uart_poll_out called after uart_poll_in",
            actual="correct order" if echo_order_ok else "wrong order or missing",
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

    # Check: no echo in the branch taken when uart_poll_in() reports no data
    # (non-zero / negative). `if (uart_poll_in(...) != 0) continue;` before
    # the echo is fine; `if (uart_poll_in(...) != 0) uart_poll_out(...)`
    # echoes a stale byte on every empty poll.
    inverted = _echo_on_failure(generated_code)
    details.append(CheckDetail(
        check_name="echo_only_on_success",
        passed=not inverted,
        expected="uart_poll_out() only on the uart_poll_in() == 0 path",
        actual="ok" if not inverted else "echoes when uart_poll_in() failed",
        check_type="constraint",
    ))

    return details
