"""Behavioral checks for sensor-filter-UART task architecture."""

import ast
import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
    strip_comments,
)
from embedeval.models import CheckDetail

_INT_CAST = re.compile(r"\(\s*(?:unsigned\s+|signed\s+)?(?:u?int(?:8|16|32|64)_t|int|long|unsigned)\s*\)")
_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a // b,  # C integer division
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}


def _define_body(code: str, name: str) -> str | None:
    match = re.search(rf"^\s*#\s*define\s+{re.escape(name)}\s+([^\n]+)", code, re.MULTILINE)
    if not match:
        return None
    return re.sub(r"/\*.*?\*/|//.*", "", match.group(1)).strip()


def _eval_int(code: str, expr: str, depth: int = 6) -> int | None:
    """Integer value of a C constant expression, expanding object-like #defines.

    Only integer literals (U/L suffixes stripped), + - * / %, parentheses and
    integer casts are accepted; anything else yields None. Never evals text.
    """
    if depth < 0:
        return None
    expr = _INT_CAST.sub("", expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)

    def _expand(match: "re.Match[str]") -> str:
        value = _eval_int(code, _define_body(code, match.group(0)) or "", depth - 1)
        return "None" if value is None else f"({value})"

    expr = re.sub(r"\b[A-Za-z_]\w*\b", _expand, expr)
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def _walk(node: ast.AST) -> int | None:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = _walk(node.operand)
            if inner is None:
                return None
            return -inner if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            left, right = _walk(node.left), _walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                return None
            return _BINOPS[type(node.op)](left, right)
        return None

    return _walk(tree)


def _call_args(code: str, api: str) -> list[list[str]]:
    """Top-level argument texts of every ``api(...)`` occurrence."""
    calls: list[list[str]] = []
    for match in re.finditer(rf"\b{re.escape(api)}\s*\(", code):
        depth, args, cur = 1, [], ""
        for ch in code[match.end():]:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    break
            if ch == "," and depth == 1:
                args.append(cur.strip())
                cur = ""
                continue
            cur += ch
        calls.append(args)
    return calls


def _timing_values_ms(code: str) -> list[int]:
    """Millisecond values used for timing: K_MSEC/K_SECONDS/k_msleep arguments,
    k_timer_start periods, and deadline steps (``next += P`` or
    ``k_uptime_get() + P``) used for drift-free absolute sleeps."""
    values: list[int | None] = []
    for api, scale in (("K_MSEC", 1), ("k_msleep", 1), ("K_SECONDS", 1000)):
        for args in _call_args(code, api):
            if len(args) == 1:
                value = _eval_int(code, args[0])
                values.append(None if value is None else value * scale)
    for match in re.finditer(r"\b\w+\s*\+=\s*([^;]+);", code):
        values.append(_eval_int(code, match.group(1)))
    for match in re.finditer(r"\bk_uptime_get(?:_32)?\s*\(\s*\)\s*\+\s*([^;)]+)", code):
        values.append(_eval_int(code, match.group(1)))
    return [v for v in values if v is not None]


_IPC_SEND = re.compile(
    r"\b(?:k_msgq_put|k_fifo_put|k_lifo_put|k_queue_append|k_queue_prepend|k_pipe_put"
    r"|k_pipe_write|k_mbox_put|k_mbox_async_put|k_sem_give|k_event_post|k_event_set"
    r"|k_poll_signal_raise|k_work_submit|k_condvar_signal|k_condvar_broadcast)\s*\("
)


def _calls_sender(code: str, block: str, depth: int = 2) -> bool:
    """``block`` calls a function (up to ``depth`` levels) that hands data to
    another thread: ``if (++ticks >= N) { publish_report(&r); }``."""
    bodies = dict(function_bodies(code))
    for name in set(re.findall(r"\b(\w+)\s*\(", block)):
        body = bodies.get(name)
        if body is None:
            continue
        if _IPC_SEND.search(body):
            return True
        if depth > 0 and _calls_sender(code, body, depth - 1):
            return True
    return False


def _decimation_factors(code: str) -> list[int]:
    """N of every ``if (count % N == 0)`` / ``if (++count >= N)`` whose block
    hands data to another thread — "send every N-th sample"."""
    factors: list[int] = []
    for match in re.finditer(r"\bif\s*\(", code):
        depth, i = 1, match.end()
        while i < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[i], 0)
            i += 1
        cond = code[match.end() : i - 1]
        brace = re.match(r"\s*\{", code[i:])
        if not brace:
            continue
        start = i + brace.end() - 1
        depth, j = 0, start
        for j in range(start, len(code)):
            depth += {"{": 1, "}": -1}.get(code[j], 0)
            if depth == 0:
                break
        block = code[start:j]
        if not _IPC_SEND.search(block) and not _calls_sender(code, block):
            continue
        for operand in re.findall(r"(?:%|>=|==)\s*([A-Za-z_]\w*|\d+[uUlL]*)", cond):
            value = _eval_int(code, operand)
            if value is None and re.fullmatch(r"[A-Za-z_]\w*", operand):
                # A moving threshold: `if (periods >= next) { ...; next += N; }`
                steps = [
                    _eval_int(code, m.group(1))
                    for m in re.finditer(
                        rf"\b{re.escape(operand)}\s*(?:\+=\s*|=\s*{re.escape(operand)}\s*\+\s*)([^;]+);",
                        code,
                    )
                ]
                same = steps and all(v == steps[0] for v in steps)
                value = steps[0] if same else None
            if value:
                factors.append(value)
    return factors



def _thread_priority_args(code: str) -> list[str | None]:
    """Priority argument text of every thread the program creates.

    K_THREAD_DEFINE(name, stack, entry, p1, p2, p3, prio, ...) and
    k_thread_create(thread, stack, size, entry, p1, p2, p3, prio, ...). A
    k_thread_create() in a helper other than main whose priority is one of
    the helper's parameters is counted at each call of the helper, with the
    argument passed there (one level).
    """
    out: list[str | None] = [
        a[6] for a in _call_args(code, "K_THREAD_DEFINE") if len(a) >= 9
    ]
    bodies = function_bodies(code)
    for func, body in bodies:
        for args in _call_args(body, "k_thread_create"):
            if len(args) < 10:
                continue
            prio = args[7]
            sig = re.search(rf"\b{re.escape(func)}\s*\(([^)]*)\)\s*\{{", code)
            params = [
                (re.findall(r"(\w+)\s*$", p.strip()) or [""])[0]
                for p in (sig.group(1).split(",") if sig else [])
            ]
            if func != "main" and prio in params:
                idx = params.index(prio)
                for caller, caller_body in bodies:
                    if caller == func:
                        continue
                    for call in _call_args(caller_body, func):
                        out.append(call[idx] if len(call) > idx else None)
            else:
                out.append(prio)
    return out


_BLOCKING_SEND = ("k_msgq_put", "k_pipe_put", "k_pipe_write", "k_mbox_put")
_OUTPUT_CALL = re.compile(
    r"\b(?:printk|printf|puts|LOG_INF|LOG_DBG|LOG_WRN|LOG_ERR|uart_poll_out|uart_tx"
    r"|uart_fifo_fill|console_putchar)\s*\("
)


def _blocking_sends_in_sensor_path(code: str) -> list[str]:
    """Queue/pipe/mailbox sends that may block, on a thread that does no output.

    The thread that hands samples to the UART side must not wait for it: a
    send with any timeout other than K_NO_WAIT stalls the 100 ms read until
    the 1 s output thread drains the queue. Sends made only by threads that
    themselves write to the UART are not the sensor path.
    """
    clean = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', strip_comments(code))
    bodies = dict(function_bodies(clean))
    entries = {"main"}
    for api, index in (("K_THREAD_DEFINE", 2), ("k_thread_create", 3)):
        for args in _call_args(clean, api):
            if len(args) > index:
                entries.add(re.sub(r"[^\w]", "", args[index]))

    def reach(name: str, budget: int = 3, seen: frozenset = frozenset()) -> set[str]:
        body = bodies.get(name)
        if body is None:
            return set()
        out = {name}
        for m in re.finditer(r"\b(\w+)\s*\(", body):
            callee = m.group(1)
            if budget > 0 and callee in bodies and callee not in seen | {name}:
                out |= reach(callee, budget - 1, seen | {name})
        return out

    reached = {e: reach(e) for e in entries if e in bodies}
    bad = []
    for func, body in bodies.items():
        for api in _BLOCKING_SEND:
            for args in _call_args(body, api):
                if not args:
                    continue
                timeout = args[-1]
                resolved = _define_body(clean, timeout) or timeout
                if resolved == "K_NO_WAIT":
                    continue
                for entry, funcs in reached.items():
                    if func in funcs and not any(
                        _OUTPUT_CALL.search(bodies[f]) for f in funcs
                    ):
                        bad.append(f"{entry}: {api}(..., {timeout})")
    return sorted(set(bad))


_WINDOW = 10
_OPERAND = r"(\([^()]*\)|[A-Za-z_]\w*|\d+[uUlL]*)"


def _window_of_ten(code: str) -> bool:
    """The moving average keeps a window of 10 samples.

    Accepted: an index taken modulo a value that resolves to 10
    (``idx = (idx + 1) % FILTER_WINDOW``), an index wrapped to 0 at a bound of
    10 (``if (++idx >= N) idx = 0;``, ``idx = (idx + 1 == N) ? 0 : idx + 1``),
    or the samples of a 10-element array shifted down by one each time
    (``memmove`` or ``buf[i] = buf[i + 1]``). Macros are resolved and string
    literals/comments ignored, so ``% 100`` or ``"%10d"`` is not a window.
    """
    c = _blank_code_noise(code)
    for m in re.finditer(rf"(?<![%=])%\s*{_OPERAND}", c):
        if _eval_int(code, m.group(1)) == _WINDOW:
            return True
    wrap = re.finditer(
        r"\bif\s*\(\s*(?:\+\+\s*)?([\w.\->]+)\s*(?:\+\+\s*)?(?:\+\s*1\s*)?(?:>=|==)\s*"
        + _OPERAND
        + r"\s*\)\s*\{?\s*([\w.\->]+)\s*=\s*0\b"
        r"|([\w.\->]+)\s*(?:\+\s*1[uU]?\s*)?(?:>=|==)\s*"
        + _OPERAND
        + r"\s*\)?\s*\?\s*0[uU]?\s*:",
        c,
    )
    for m in wrap:
        if m.group(1) is not None:
            if m.group(1) == m.group(3) and _eval_int(code, m.group(2)) == _WINDOW:
                return True
        elif _eval_int(code, m.group(5)) == _WINDOW:
            return True
    ten_arrays = {
        m.group(1)
        for m in re.finditer(r"\b(\w+)\s*\[\s*([^\[\]]+?)\s*\]\s*(?:=|;)", c)
        if _eval_int(code, m.group(2)) == _WINDOW
    }
    for name in ten_arrays:
        n = re.escape(name)
        if re.search(
            rf"\bmemmove\s*\(\s*&?\s*{n}\b"
            rf"|\b{n}\s*\[\s*(\w+)\s*\]\s*=\s*{n}\s*\[\s*\1\s*\+\s*1\s*\]"
            rf"|\b{n}\s*\[\s*(\w+)\s*-\s*1\s*\]\s*=\s*{n}\s*\[\s*\2\s*\]"
            rf"|\b{n}\s*\[\s*(\w+)\s*\]\s*=\s*{n}\s*\[\s*\3\s*-\s*1\s*\]",
            c,
        ):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: At least 2 threads defined (task decomposition). A
    # k_thread_create() inside a start_thread(entry, prio, ...) wrapper counts
    # once per call of the wrapper.
    thread_prio_args = _thread_priority_args(stripped)
    thread_defs = len(thread_prio_args)
    details.append(CheckDetail(
        check_name="multiple_threads",
        passed=thread_defs >= 2,
        expected="At least 2 threads (sensor and output separated)",
        actual=f"{thread_defs} thread definitions found",
        check_type="constraint",
    ))

    # Check 2: Inter-thread communication (not shared globals)
    has_ipc = any(kw in stripped for kw in [
        "k_msgq", "k_fifo", "k_pipe", "k_mbox", "k_queue",
    ])
    details.append(CheckDetail(
        check_name="inter_thread_communication",
        passed=has_ipc,
        expected="Message queue, FIFO, pipe, or mailbox for inter-thread data",
        actual="IPC mechanism found" if has_ipc else "no IPC — likely using shared globals (race condition risk)",
        check_type="constraint",
    ))

    # Check 3: Sensor thread has a different priority than the output thread.
    # K_THREAD_DEFINE(name, stack, entry, p1, p2, p3, prio, options, delay)
    # k_thread_create(thread, stack, size, entry, p1, p2, p3, prio, options, delay)
    # K_PRIO_PREEMPT(n) is n; K_PRIO_COOP(n) is n - 16 (default
    # CONFIG_NUM_COOP_PRIORITIES), so both resolve through #defines.
    prio_code = re.sub(r"\bK_PRIO_PREEMPT\s*\(", "(", stripped)
    prio_code = re.sub(r"\bK_PRIO_COOP\s*\(", "(-16)+(", prio_code)
    raw_prios = [p for p in thread_prio_args if p is not None]
    priorities = [
        _eval_int(
            prio_code,
            re.sub(
                r"\bK_PRIO_COOP\s*\(",
                "(-16)+(",
                re.sub(r"\bK_PRIO_PREEMPT\s*\(", "(", p),
            ),
        )
        for p in raw_prios
    ]
    priorities = [p for p in priorities if p is not None]
    has_priority_diff = len(set(priorities)) >= 2
    details.append(CheckDetail(
        check_name="priority_differentiation",
        passed=has_priority_diff,
        expected="Sensor and output threads have different priorities",
        actual=f"priorities: {priorities}" if priorities else f"could not extract priorities (raw tokens: {raw_prios})",
        check_type="constraint",
    ))

    # Check 4: Periodic sensor read (100ms interval): a relative sleep, timer
    # period or absolute-deadline step that resolves to 100 ms.
    timing_ms = _timing_values_ms(stripped)
    sensor_period = 100
    has_periodic = sensor_period in timing_ms
    details.append(CheckDetail(
        check_name="periodic_sensor_read",
        passed=has_periodic,
        expected="100ms periodic sensor read interval",
        actual="100ms period found" if has_periodic else f"no 100ms period (timing ms {timing_ms})",
        check_type="constraint",
    ))

    # Check 5: Moving average over the last 10 samples: a circular index that
    # wraps at a value resolving to 10, or a 10-element buffer shifted down.
    has_circular = _window_of_ten(generated_code)
    details.append(CheckDetail(
        check_name="circular_buffer_filter",
        passed=has_circular,
        expected="Moving average over a 10-sample window (index wrap at 10 or shifted buffer)",
        actual="10-sample window found" if has_circular else "no 10-sample window (wrap/shift)",
        check_type="constraint",
    ))

    # Check 6: UART output at 1-second interval (not 100ms): a 1000 ms timing
    # value, or every N-th 100 ms sample handed to the output thread (N = 10).
    decimation = _decimation_factors(stripped)
    has_uart_period = 1000 in timing_ms or any(
        n * sensor_period == 1000 for n in decimation
    )
    details.append(CheckDetail(
        check_name="uart_output_1s_interval",
        passed=has_uart_period,
        expected="UART output every 1 second (not coupled to 100ms sensor rate)",
        actual=(
            "1s interval found"
            if has_uart_period
            else f"no 1s interval (timing ms {timing_ms}, every-N {decimation})"
        ),
        check_type="constraint",
    ))

    # Check 7: No blocking UART in sensor thread.
    # The sensor function should NOT contain uart_poll_out or printk.
    sensor_funcs = re.findall(r'void\s+(\w*sensor\w*)\s*\(', stripped, re.IGNORECASE)
    uart_in_sensor = False
    for func_name in sensor_funcs:
        body = extract_function_body(stripped, func_name)
        if body and ("uart_poll_out" in body or "printk" in body):
            uart_in_sensor = True
    details.append(CheckDetail(
        check_name="no_blocking_io_in_sensor",
        passed=not uart_in_sensor,
        expected="No UART/printk calls in sensor thread (decoupled architecture)",
        actual="clean" if not uart_in_sensor else "UART output in sensor thread — violates decoupling",
        check_type="constraint",
    ))

    # Check 8: Cross-platform contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Check: the sensor path never waits on the UART side (requirement 4):
    # no blocking queue/pipe/mailbox send on a thread that does no output.
    blocking = _blocking_sends_in_sensor_path(generated_code)
    details.append(CheckDetail(
        check_name="sensor_send_non_blocking",
        passed=not blocking,
        expected="Sensor thread hands data over with K_NO_WAIT (never waits for the UART thread)",
        actual="ok" if not blocking else f"blocking send on the sensor path: {blocking}",
        check_type="constraint",
    ))

    return details
