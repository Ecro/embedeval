"""Behavioral checks for STM32 HAL UART interrupt receive application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments
import re as _irq_re
from embedeval.check_utils import blank_comments as _irq_blank_comments
from embedeval.check_utils import function_bodies as _irq_function_bodies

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


# --- IRQ-handler servicing (hardening round 2, 2026-12-09) ----------------
# A vector handler (`<X>_IRQHandler`) that the code defines must service its
# peripheral, or its flag stays set and the HAL callback never runs. Valid:
# any HAL_*IRQHandler() dispatch, a __HAL_*_CLEAR_*() macro, an LL_*Clear*()
# call, a register write (`DMA2->LIFCR = ...`, `TIM2->SR &= ~...`,
# `EXTI->PR = ...`, WRITE_REG/CLEAR_BIT), each also through local helpers
# (CubeMX-style `void TIM2_IRQHandler(void) { my_isr(); }`). A call to a
# function this file does not define is opaque and accepted. A handler the
# file does not define is not judged here.
_IRQ_SERVICE = _irq_re.compile(
    r"\bHAL_\w*IRQHandler\s*\("
    r"|\b__HAL_\w*CLEAR\w*\s*\("
    r"|\bLL_\w*Clear\w*\s*\("
    r"|\b(?:CLEAR_BIT|SET_BIT|WRITE_REG|MODIFY_REG|CLEAR_REG)\s*\("
    r"|\b(?!NVIC\b|SCB\b)\w+\s*->\s*[A-Z][A-Z0-9_]*\s*(?:\[[^\]]*\]\s*)?(?:[&|^]?=(?!=))"
)
_IRQ_LIBRARY_CALL = _irq_re.compile(
    r"(?:HAL_|__|LL_|NVIC_|port|os[A-Z]|(?:x|v|ux|pv|ul)[A-Z]|UNUSED$|if$|while$|for$|switch$|"
    r"return$|sizeof$|s?n?printf$|puts$|putchar$|mem\w+$|str\w+$)"
)


def _irq_blank(code: str) -> str:
    return _irq_re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), _irq_blank_comments(code)
    )


def _irq_reach(bodies: dict[str, str], name: str, depth: int = 3) -> tuple[str, bool]:
    """Text of `name`'s body plus the local helpers it calls, and whether it
    calls a function the file does not define (opaque: not judged)."""
    text, opaque, seen, todo = "", False, set(), [(name, depth)]
    while todo:
        fn, d = todo.pop()
        if fn in seen:
            continue
        seen.add(fn)
        body = bodies.get(fn, "")
        text += "\n" + body
        for call in _irq_re.findall(r"\b(\w+)\s*\(", body):
            if call in bodies:
                if d > 0:
                    todo.append((call, d - 1))
            elif not _IRQ_LIBRARY_CALL.match(call):
                opaque = True
    return text, opaque


def irq_handlers_unserviced(
    code: str, handler_re: str, extra_service: str | None = None, dispatch: str | None = None
) -> list[str]:
    """Defined handlers matching `handler_re` that never service the peripheral
    (or, with `dispatch`, never reach the code the prompt puts behind the IRQ:
    the HAL dispatcher, a callback, or the ISR work itself)."""
    bodies = dict(_irq_function_bodies(_irq_blank(code)))
    service = _IRQ_SERVICE if extra_service is None else _irq_re.compile(
        _IRQ_SERVICE.pattern + "|" + extra_service
    )
    bad = []
    for name in bodies:
        if not _irq_re.fullmatch(handler_re, name):
            continue
        text, opaque = _irq_reach(bodies, name)
        if opaque:
            continue
        if not service.search(text) or (dispatch is not None and not _irq_re.search(dispatch, text)):
            bad.append(name)
    return bad
# --------------------------------------------------------------------------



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

    # Check: the USART IRQ handler services its peripheral (HAL dispatch,
    # flag clear or register write, also through local helpers); an empty
    # handler leaves the flag set (IRQ storm) and the HAL callback never runs.
    unserviced = irq_handlers_unserviced(
        generated_code,
        r'U(?:S)?ART\d+_IRQHandler',
        extra_service=r'\bLL_USART_ReceiveData\w*\s*\(|->\s*R?DR\b',
        dispatch=r'\bHAL_UART_IRQHandler\s*\(|\b\w*Callback\s*\(|\bLL_USART_ReceiveData\w*\s*\(|->\s*R?DR\b',
    )
    details.append(
        CheckDetail(
            check_name="irq_handler_services_peripheral",
            passed=not unserviced,
            expected="USART IRQ handler clears the flag and reaches the HAL callback (HAL_*_IRQHandler does both)",
            actual="serviced" if not unserviced else f"handler never clears the flag or never reaches the callback: {unserviced}",
            check_type="constraint",
        )
    )

    return details
