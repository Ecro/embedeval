"""Behavioral checks for STM32 HAL GPIO LED + button interrupt application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
import re as _irq_re
from embedeval.check_utils import blank_comments as _irq_blank_comments
from embedeval.check_utils import function_bodies as _irq_function_bodies


_PORT_CLK = "embedeval_gpio_clk_on_"
_PORT_INIT = "embedeval_gpio_init_on_"


def _resolve_port(code: str, expr: str, depth: int = 4) -> str | None:
    """Port letter of a GPIOx expression, following #define chains."""
    expr = expr.strip().strip("()").strip()
    m = re.fullmatch(r"GPIO([A-K])", expr)
    if m:
        return m.group(1)
    if depth and re.fullmatch(r"[A-Za-z_]\w*", expr):
        d = re.search(rf"^\s*#\s*define\s+{re.escape(expr)}\s+(\S[^\n]*)$", code, re.MULTILINE)
        if d:
            return _resolve_port(code, d.group(1), depth - 1)
    return None


def _expand_nullary_macros(text: str, depth: int = 4) -> str:
    """Inline zero-argument function-like macros (``#define LED_CLK() ...``)
    at their call sites, so a clock enable wrapped in a board macro is seen
    where it is invoked. The ``#define`` lines themselves are left alone (they
    sit outside any function, so they never count as a call)."""
    defs = {
        name: body
        for name, body in re.findall(
            r"^[ \t]*#[ \t]*define[ \t]+(\w+)\(\s*\)[ \t]*([^\n]*)$", text, re.MULTILINE
        )
        # single-line bodies with balanced braces only: a `do { \` opener
        # spliced into a function would unbalance its brace matching
        if not body.rstrip().endswith("\\") and body.count("{") == body.count("}")
    }
    if not defs:
        return text
    call = re.compile(r"\b(" + "|".join(map(re.escape, defs)) + r")\s*\(\s*\)")
    lines = text.split("\n")
    for _ in range(depth):
        changed = False
        for i, line in enumerate(lines):
            if re.match(r"^[ \t]*#", line):
                continue
            new = call.sub(lambda m: f"({defs[m.group(1)]})", line)
            if new != line:
                lines[i], changed = new, True
        if not changed:
            break
    return "\n".join(lines)


def _ports_clocked_before_init(code: str) -> tuple[bool, list[str]]:
    """Every port passed to HAL_GPIO_Init has its clock enabled first.

    The clock may be enabled with __HAL_RCC_GPIOx_CLK_ENABLE, an RCC AHB1ENR
    write naming GPIOxEN, or the LL enable; ordering follows helper calls.
    Returns (ok, ports that are configured unclocked).
    """
    text = blank_comments(code)
    marked = _expand_nullary_macros(text)
    for letter in "ABCDEFGHIK":
        marked = re.sub(
            rf"\b__HAL_RCC_GPIO{letter}_CLK_ENABLE\s*\(", f"{_PORT_CLK}{letter}(", marked
        )
        marked = re.sub(
            rf"^([^;\n]*\b(?:RCC_AHB1ENR_GPIO{letter}EN|LL_AHB1_GRP1_PERIPH_GPIO{letter})\b)",
            rf"{_PORT_CLK}{letter}() , \1",
            marked,
            flags=re.MULTILINE,
        )
    bad: list[str] = []
    ports: set[str] = set()

    def _init(m: "re.Match[str]") -> str:
        port = _resolve_port(text, m.group(1))
        if port is None:
            return m.group(0)
        ports.add(port)
        return f"{_PORT_INIT}{port}({m.group(1)},"

    marked = re.sub(r"\bHAL_GPIO_Init\s*\(\s*([^,()]+),", _init, marked)
    for port in sorted(ports):
        if not ordered_in_call_flow(marked, [f"{_PORT_CLK}{port}"], [f"{_PORT_INIT}{port}"]):
            bad.append(f"GPIO{port}")
    return not bad, bad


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
def _exti_lines(handler: str) -> set[int] | None:
    m = _irq_re.fullmatch(r"EXTI(\d+)(?:_(\d+))?_IRQHandler", handler)
    if not m:
        return None
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    return set(range(min(a, b), max(a, b) + 1))


def _pins_of(code: str, expr: str, depth: int = 6) -> set[int] | None:
    """GPIO pin numbers named by a pin-mask expression (GPIO_PIN_n, 1U << n,
    #define chains, `|` unions), or None when it is not a constant."""
    defs = {
        m.group(1): m.group(2).strip()
        for m in _irq_re.finditer(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+([^\n]+)", code, _irq_re.MULTILINE)
    }
    for _ in range(depth):
        new = _irq_re.sub(
            r"\b(?!GPIO_PIN_\d+\b)[A-Za-z_]\w*\b",
            lambda m: f"({defs[m.group(0)]})" if m.group(0) in defs else m.group(0),
            expr,
        )
        if new == expr:
            break
        expr = new
    pins = set(int(n) for n in _irq_re.findall(r"\bGPIO_PIN_(\d+)\b", expr))
    pins |= set(int(n) for n in _irq_re.findall(r"\b0*1[uUlL]*\s*<<\s*(\d+)", expr))
    rest = _irq_re.sub(r"\bGPIO_PIN_\d+\b|\b0*1[uUlL]*\s*<<\s*\d+|\(\s*u?int\d+_t\s*\)|[()|\s]", "", expr)
    if rest or not pins:
        return None
    return pins


def exti_handlers_wrong_pin(code: str) -> list[str]:
    """EXTI handlers whose every constant-pin HAL dispatch/clear names a pin
    the vector does not serve (EXTI0 -> pin 0, EXTI9_5 -> 5..9, ...)."""
    b = _irq_blank(code)
    bodies = dict(_irq_function_bodies(b))
    bad = []
    for name in bodies:
        lines = _exti_lines(name)
        if lines is None:
            continue
        text, _ = _irq_reach(bodies, name)
        if _irq_re.search(r"\b(?!NVIC\b)\w+\s*->\s*[A-Z][A-Z0-9_]*\s*=|\bLL_EXTI_ClearFlag\w*\s*\(|"
                          r"\b(?:WRITE_REG|SET_BIT|CLEAR_BIT)\s*\(", text):
            continue
        resolved, unresolved = [], False
        for m in _irq_re.finditer(r"\b(?:HAL_GPIO_EXTI_IRQHandler|__HAL_GPIO_EXTI_CLEAR_(?:IT|FLAG))\s*\(", text):
            depth, i = 1, m.end()
            while i < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[i], 0)
                i += 1
            pins = _pins_of(b, text[m.end() : i - 1])
            if pins is None:
                unresolved = True
            else:
                resolved.append(pins)
        if resolved and not unresolved and not any(p & lines for p in resolved):
            bad.append(name)
    return bad


# --------------------------------------------------------------------------


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate STM32 HAL GPIO behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Clock enabled BEFORE GPIO init (ordering critical)
    rcc_pos = -1
    for token in ["__HAL_RCC_GPIOD_CLK_ENABLE", "__HAL_RCC_GPIOA_CLK_ENABLE", "__HAL_RCC_GPIO"]:
        pos = find_in_code(generated_code, token)
        if pos != -1:
            rcc_pos = pos if rcc_pos == -1 else min(rcc_pos, pos)

    gpio_init_pos = find_in_code(generated_code, "HAL_GPIO_Init")
    clock_before_init = rcc_pos != -1 and gpio_init_pos != -1 and rcc_pos < gpio_init_pos
    details.append(
        CheckDetail(
            check_name="clock_enabled_before_gpio_init",
            passed=clock_before_init,
            expected="RCC clock enable called before HAL_GPIO_Init",
            actual="correct order" if clock_before_init else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 1b: each port that is configured has its own clock enabled
    # before it is configured (one port's clock does not clock another).
    ports_ok, unclocked = _ports_clocked_before_init(generated_code)
    details.append(
        CheckDetail(
            check_name="each_port_clocked_before_init",
            passed=ports_ok,
            expected="clock of every configured GPIO port enabled before HAL_GPIO_Init on it",
            actual="all clocked" if ports_ok else f"configured without clock: {unclocked}",
            check_type="constraint",
        )
    )

    # Check 2: EXTI interrupt mode configured (rising/falling/both edge)
    has_it_mode = any(
        p in generated_code
        for p in [
            "GPIO_MODE_IT_RISING",
            "GPIO_MODE_IT_FALLING",
            "GPIO_MODE_IT_RISING_FALLING",
        ]
    )
    details.append(
        CheckDetail(
            check_name="exti_interrupt_mode_set",
            passed=has_it_mode,
            expected="GPIO configured with GPIO_MODE_IT_RISING or similar",
            actual="present" if has_it_mode else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: NVIC priority set before enabling IRQ
    set_prio_pos = find_in_code(generated_code, "HAL_NVIC_SetPriority")
    enable_irq_pos = find_in_code(generated_code, "HAL_NVIC_EnableIRQ")
    nvic_order_ok = (
        set_prio_pos != -1
        and enable_irq_pos != -1
        and set_prio_pos < enable_irq_pos
    )
    details.append(
        CheckDetail(
            check_name="nvic_priority_set_before_enable",
            passed=nvic_order_ok,
            expected="HAL_NVIC_SetPriority called before HAL_NVIC_EnableIRQ",
            actual="correct order" if nvic_order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 4: HAL_GPIO_EXTI_Callback defined (not just IRQHandler alone)
    has_exti_callback = scoped_contains(generated_code, 'HAL_GPIO_EXTI_Callback', scope='code_only')
    details.append(
        CheckDetail(
            check_name="exti_callback_defined",
            passed=has_exti_callback,
            expected="HAL_GPIO_EXTI_Callback override defined",
            actual="present" if has_exti_callback else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: LED toggle done via HAL (not busy-wait polling button in loop)
    has_toggle = scoped_contains(generated_code, 'HAL_GPIO_TogglePin', scope='code_only')
    details.append(
        CheckDetail(
            check_name="led_toggled_via_hal",
            passed=has_toggle,
            expected="HAL_GPIO_TogglePin called for LED",
            actual="present" if has_toggle else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: No busy-wait polling of button pin in main loop
    # (LLM failure: while(1) { if(HAL_GPIO_ReadPin...) toggle } instead of using interrupt)
    has_read_in_loop = scoped_contains(generated_code, 'HAL_GPIO_ReadPin', scope='code_only')
    # If ReadPin is present, check it's not the primary mechanism (callback must also exist)
    no_polling_only = not has_read_in_loop or has_exti_callback
    details.append(
        CheckDetail(
            check_name="no_button_polling_loop",
            passed=no_polling_only,
            expected="Button read via interrupt callback, not polling in main loop",
            actual="interrupt used" if no_polling_only else "polling only, no callback",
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

    # Check: the EXTI IRQ handler services its peripheral (HAL dispatch,
    # flag clear or register write, also through local helpers); an empty
    # handler leaves the flag set (IRQ storm) and the HAL callback never runs.
    unserviced = irq_handlers_unserviced(generated_code, r'EXTI\d+(?:_\d+)?_IRQHandler')
    details.append(
        CheckDetail(
            check_name="irq_handler_services_peripheral",
            passed=not unserviced,
            expected="EXTI IRQ handler calls the HAL IRQ handler or clears the flag",
            actual="serviced" if not unserviced else f"handler never services the peripheral: {unserviced}",
            check_type="constraint",
        )
    )

    # Check: an EXTI handler dispatches/clears a pin on its own line
    # (EXTI0_IRQHandler -> GPIO_PIN_0). Naming another pin leaves the PA0
    # pending bit set (IRQ storm) and the callback never sees the button.
    wrong_pin = exti_handlers_wrong_pin(generated_code)
    details.append(
        CheckDetail(
            check_name="exti_handler_pin_matches_line",
            passed=not wrong_pin,
            expected="HAL_GPIO_EXTI_IRQHandler / EXTI clear names a pin served by that EXTI vector",
            actual="matches" if not wrong_pin else f"handler services a pin of another EXTI line: {wrong_pin}",
            check_type="constraint",
        )
    )

    return details
