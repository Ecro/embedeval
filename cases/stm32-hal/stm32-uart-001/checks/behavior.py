"""Behavioral checks for STM32 HAL UART interrupt receive application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments

_CLK_ENABLE = re.compile(r"\b(__HAL_RCC_U(?:S)?ART\d*_CLK_ENABLE)\s*\(")
_CALL = re.compile(r"\b(\w+)\s*\(")
_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')


def _reaches(bodies: dict[str, str], body: str, api: str, depth: int, seen: frozenset[str]) -> bool:
    """Whether ``body`` calls ``api`` directly or via local helpers (``depth`` levels)."""
    body = _STRING.sub('""', body)  # printf("... HAL_UART_Receive_IT(") is no call
    for m in _CALL.finditer(body):
        name = m.group(1)
        if name == api:
            return True
        if depth > 0 and name in bodies and name not in seen:
            if _reaches(bodies, bodies[name], api, depth - 1, seen | {name}):
                return True
    return False


_RX_START = [
    "HAL_UART_Receive_IT",
    "HAL_UART_Receive_DMA",
    "HAL_UARTEx_ReceiveToIdle_IT",
    "HAL_UARTEx_ReceiveToIdle_DMA",
]
_ABORT_CALLBACKS = ["HAL_UART_AbortReceiveCpltCallback", "HAL_UART_AbortCpltCallback"]


def _error_callback_recovers(code: str) -> bool:
    """HAL_UART_ErrorCallback gets reception going again.

    HAL stops interrupt reception on an overrun and reports it here, so an
    error callback that only counts (or does nothing) leaves the echo dead.
    Accepted: the callback reaches a receive start (directly or through local
    helpers, re-initialising first is fine); it aborts and an abort-complete
    callback restarts; or it sets a variable that another function tests in
    a condition guarding a receive start (deferred restart from the main
    loop).
    """
    blanked = _STRING.sub('""', strip_comments(code))
    bodies = dict(function_bodies(blanked))
    err = bodies.get("HAL_UART_ErrorCallback")
    if err is None:
        return False
    seen = frozenset({"HAL_UART_ErrorCallback"})
    if any(_reaches(bodies, err, api, 3, seen) for api in _RX_START):
        return True
    for cb in _ABORT_CALLBACKS:
        if cb in bodies and any(
            _reaches(bodies, bodies[cb], api, 3, frozenset({cb})) for api in _RX_START
        ):
            if re.search(r"\bHAL_UART_Abort\w*_IT\s*\(", err):
                return True
    flags = set(re.findall(r"\b([A-Za-z_]\w*)\s*(?:=(?!=)|\+\+|\+=|\|=)", err))
    flags |= set(re.findall(r"\+\+\s*([A-Za-z_]\w*)", err))
    flags -= {"huart"}
    for name, body in bodies.items():
        if name == "HAL_UART_ErrorCallback":
            continue
        for cond in re.finditer(r"\b(?:if|while)\s*\(([^{;]*)\)\s*\{?", body):
            if not any(re.search(rf"\b{re.escape(f)}\b", cond.group(1)) for f in flags):
                continue
            tail = body[cond.end(): cond.end() + 600]
            if any(_reaches(bodies, tail, api, 2, frozenset({name})) for api in _RX_START):
                return True
    return False


def _uart_clock_before_init(code: str) -> bool:
    """USART clock is enabled before HAL_UART_Init touches the peripheral.

    Either the clock enable precedes HAL_UART_Init along the call flow
    (helpers followed), or it sits in HAL_UART_MspInit(), which
    HAL_UART_Init() itself calls before programming the registers — the
    standard CubeMX layout.
    """
    stripped = strip_comments(code)
    clk_names = sorted(set(_CLK_ENABLE.findall(stripped)))
    if not clk_names or not re.search(r"\bHAL_UART_Init\s*\(", stripped):
        return False
    msp = dict(function_bodies(code)).get("HAL_UART_MspInit")
    if msp is not None and _CLK_ENABLE.search(msp):
        return True
    return ordered_in_call_flow(code, clk_names, ["HAL_UART_Init"])


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate STM32 HAL UART behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Baud rate configured as 115200
    has_baud = scoped_contains(generated_code, '115200', scope='code_only')
    details.append(
        CheckDetail(
            check_name="baud_rate_115200_configured",
            passed=has_baud,
            expected="BaudRate = 115200",
            actual="present" if has_baud else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: Interrupt receive (not polling) is the primary receive mechanism
    # LLM failure: uses HAL_UART_Receive (blocking/polling) instead of _IT
    has_receive_it = scoped_contains(generated_code, 'HAL_UART_Receive_IT', scope='code_only')
    has_polling_only = scoped_contains(generated_code, 'HAL_UART_Receive', scope='code_only') and not has_receive_it
    details.append(
        CheckDetail(
            check_name="non_polling_receive",
            passed=has_receive_it and not has_polling_only,
            expected="HAL_UART_Receive_IT used (interrupt mode, not polling)",
            actual="interrupt" if has_receive_it else "polling or missing",
            check_type="constraint",
        )
    )

    # Check 3: RxCpltCallback defined to handle completed receive
    has_rx_callback = scoped_contains(generated_code, 'HAL_UART_RxCpltCallback', scope='code_only')
    details.append(
        CheckDetail(
            check_name="rx_complete_callback_defined",
            passed=has_rx_callback,
            expected="HAL_UART_RxCpltCallback override defined",
            actual="present" if has_rx_callback else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Receive re-armed in callback (critical: _IT is one-shot, must re-arm)
    # LLM failure: calls Receive_IT once in main but never re-arms in callback
    # (directly, or through a local helper such as a `rx_start()` wrapper).
    bodies = dict(function_bodies(generated_code))
    rx_cb = bodies.get("HAL_UART_RxCpltCallback")
    rearm_in_callback = rx_cb is not None and _reaches(
        bodies, rx_cb, "HAL_UART_Receive_IT", 2, frozenset({"HAL_UART_RxCpltCallback"})
    )
    details.append(
        CheckDetail(
            check_name="receive_it_rearmed_in_callback",
            passed=rearm_in_callback,
            expected="HAL_UART_Receive_IT re-armed inside RxCpltCallback",
            actual="present" if rearm_in_callback else "missing — one-shot not re-armed",
            check_type="constraint",
        )
    )

    # Check 5: Error callback defined
    has_error_callback = scoped_contains(generated_code, 'HAL_UART_ErrorCallback', scope='code_only')
    details.append(
        CheckDetail(
            check_name="error_callback_defined",
            passed=has_error_callback,
            expected="HAL_UART_ErrorCallback override defined",
            actual="present" if has_error_callback else "missing",
            check_type="exact_match",
        )
    )

    # Check 5b: the error callback restarts reception (prompt: handle UART
    # errors appropriately). HAL aborts interrupt reception on an overrun,
    # so a callback that does nothing leaves the echo dead.
    recovers = _error_callback_recovers(generated_code)
    details.append(
        CheckDetail(
            check_name="error_callback_restarts_reception",
            passed=recovers,
            expected="HAL_UART_ErrorCallback re-arms reception (directly or via a flag the main loop acts on)",
            actual="restarts" if recovers else "reception is never restarted after an error",
            check_type="constraint",
        )
    )

    # Check 6: Clock enable before HAL_UART_Init (ordering)
    clock_before_init = _uart_clock_before_init(generated_code)
    details.append(
        CheckDetail(
            check_name="uart_clock_before_init",
            passed=clock_before_init,
            expected="UART clock enabled before HAL_UART_Init",
            actual="correct order" if clock_before_init else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "STM32_HAL"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/POSIX APIs (STM32 HAL is expected)",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
