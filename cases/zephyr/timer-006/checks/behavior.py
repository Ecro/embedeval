"""Behavioral checks for hardware counter precise timing application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, strip_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies


_ISR_FORBIDDEN = re.compile(
    r"\b(?:k_sleep|k_msleep|k_usleep|k_yield|k_thread_join|printk|printf|puts|vprintk"
    r"|LOG_INF|LOG_DBG|LOG_WRN|LOG_ERR|LOG_HEXDUMP_\w+"
    r"|k_(?:mutex|sem|condvar|event|poll_signal|msgq|fifo|lifo|queue|pipe|mbox|stack)_\w+)\s*\("
)
_CB_NAMES = ["alarm_callback", "counter_callback", "counter_alarm_callback",
             "timer_callback", "timer_handler", "alarm_handler", "cb"]


def _isr_forbidden_calls(code: str) -> list[str]:
    """Forbidden calls reachable from the counter alarm callback."""
    clean = blank_comments(code)
    clean = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', clean)
    bodies = dict(function_bodies(clean))
    callbacks = set(re.findall(r"(?:\.|->)\s*callback\s*=\s*&?\s*(\w+)", clean))
    callbacks |= {name for name in _CB_NAMES if name in bodies}
    found: list[str] = []

    def walk(name: str, budget: int, seen: frozenset) -> None:
        body = bodies.get(name)
        if body is None:
            return
        for m in _ISR_FORBIDDEN.finditer(body):
            found.append(m.group(0).rstrip("( "))
        for m in re.finditer(r"\b(\w+)\s*\(", body):
            callee = m.group(1)
            if budget > 0 and callee in bodies and callee not in seen:
                walk(callee, budget - 1, seen | {callee})

    for cb in callbacks:
        walk(cb, 2, frozenset({cb}))
    return sorted(set(found))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate hardware counter behavioral properties and ISR constraints."""
    details: list[CheckDetail] = []

    # Check 1: counter_start before alarm setup
    start_pos = find_in_code(generated_code, "counter_start")
    alarm_pos = find_in_code(generated_code, "counter_set_channel_alarm")
    order_ok = start_pos != -1 and alarm_pos != -1 and start_pos < alarm_pos
    details.append(
        CheckDetail(
            check_name="counter_start_before_alarm",
            passed=order_ok,
            expected="counter_start() called before counter_set_channel_alarm()",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: the alarm callback (ISR context) neither blocks, prints, nor
    # uses a synchronization primitive (the prompt forbids all three; atomic
    # stores and plain volatile writes are fine). The callback is the
    # function given as `.callback`, followed into its helpers.
    isr_calls = _isr_forbidden_calls(generated_code)
    details.append(
        CheckDetail(
            check_name="isr_non_blocking",
            passed=not isr_calls,
            expected="Alarm callback makes no sleep, print or synchronization-primitive call",
            actual="non-blocking" if not isr_calls else f"forbidden in callback: {isr_calls}",
            check_type="constraint",
        )
    )

    # Check 3: Elapsed time calculated (subtraction of two counter values)
    has_elapsed = scoped_contains(generated_code, '-', scope='code_only') and "ticks" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="elapsed_ticks_calculated",
            passed=has_elapsed,
            expected="Elapsed ticks calculated as difference of two counter reads",
            actual="present" if has_elapsed else "missing",
            check_type="constraint",
        )
    )

    # Check 4: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() called for counter device",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 5: counter_get_value called at least twice (before and after)
    get_count = generated_code.count("counter_get_value")
    two_reads = get_count >= 2
    details.append(
        CheckDetail(
            check_name="counter_read_twice",
            passed=two_reads,
            expected="counter_get_value() called at least twice for measurement",
            actual=f"counter_get_value called {get_count} time(s)",
            check_type="constraint",
        )
    )

    # Check 6: Real-time constraint — no unbounded busy-wait loop as timing mechanism
    has_busy_wait_timing = bool(re.search(r"while\s*\(\s*!\s*alarm_ticks\s*\)", generated_code))
    details.append(
        CheckDetail(
            check_name="no_busy_wait_for_timing",
            passed=not has_busy_wait_timing,
            expected="k_sleep used to wait for alarm, not busy-wait polling",
            actual="busy-wait found" if has_busy_wait_timing else "clean",
            check_type="constraint",
        )
    )

    # Check 7: Variable written in alarm callback must be declared volatile
    # LLM failure: compiler optimizes away read in main if variable not volatile
    alarm_cb_match = re.search(
        r"(?:alarm_callback|counter_callback|counter_alarm_callback|\bcb\b)\s*\([^)]*\)\s*\{([^}]*)\}",
        generated_code,
        re.DOTALL,
    )
    alarm_var_volatile = False
    if alarm_cb_match:
        cb_body = alarm_cb_match.group(1)
        # Find assignment target in callback (assigned variable name)
        assigned = re.findall(r"\b(\w+)\s*=\s*[^=]", cb_body)
        if assigned:
            for var in assigned:
                if var in ("return", "NULL"):
                    continue
                # Look for volatile in the declaration of that variable
                decl_pattern = rf"volatile\s+\w+\s+{re.escape(var)}\b|volatile\s+\w+\s+\*?\s*{re.escape(var)}\b"
                if re.search(decl_pattern, generated_code):
                    alarm_var_volatile = True
                    break
    # Also accept a broad check: volatile.*alarm or volatile.*ticks or volatile.*count
    if not alarm_var_volatile:
        alarm_var_volatile = bool(
            re.search(r"volatile\s+\w+\s+\w*(?:alarm|ticks|count|flag)\w*", generated_code)
        )
    details.append(
        CheckDetail(
            check_name="alarm_value_is_volatile",
            passed=alarm_var_volatile,
            expected="Variable written in alarm callback declared volatile",
            actual="volatile" if alarm_var_volatile else "not volatile - compiler may discard read",
            check_type="constraint",
        )
    )

    # Check 8: counter_stop() called AFTER counter_get_value (releases hardware resource)
    # LLM failure: forgetting counter_stop or calling it before the measurement read
    stop_pos = generated_code.rfind("counter_stop")
    get_pos = generated_code.rfind("counter_get_value")  # last read = final measurement
    counter_stopped_after_use = (
        stop_pos != -1 and get_pos != -1 and stop_pos > get_pos
    )
    details.append(
        CheckDetail(
            check_name="counter_stopped_after_use",
            passed=counter_stopped_after_use,
            expected="counter_stop() called after final counter_get_value() to release hardware",
            actual="stopped after use" if counter_stopped_after_use else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 9: a relative alarm offset is not built from an absolute counter
    # reading. Without COUNTER_ALARM_CFG_ABSOLUTE, alarm ticks are relative to
    # the current counter value, so "initial + offset" fires ~initial ticks late.
    code = strip_comments(generated_code)
    read_vars = set(re.findall(r"\bcounter_get_value\s*\([^,]+,\s*&\s*(\w+)\s*\)", code))
    tick_exprs = re.findall(r"\.\s*ticks\s*=\s*([^,;}]+)", code)
    absolute = scoped_contains(code, "COUNTER_ALARM_CFG_ABSOLUTE")
    offset_from_reading = not absolute and any(
        re.search(rf"\b{re.escape(v)}\b", expr) for expr in tick_exprs for v in read_vars
    )
    details.append(
        CheckDetail(
            check_name="relative_alarm_offset",
            passed=not offset_from_reading,
            expected="Relative alarm ticks are an offset, or COUNTER_ALARM_CFG_ABSOLUTE is set",
            actual=(
                "absolute counter reading used as a relative offset"
                if offset_from_reading
                else "ok"
            ),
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
