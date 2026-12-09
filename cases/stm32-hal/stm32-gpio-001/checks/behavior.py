"""Behavioral checks for STM32 HAL GPIO LED + button interrupt application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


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


def _ports_clocked_before_init(code: str) -> tuple[bool, list[str]]:
    """Every port passed to HAL_GPIO_Init has its clock enabled first.

    The clock may be enabled with __HAL_RCC_GPIOx_CLK_ENABLE, an RCC AHB1ENR
    write naming GPIOxEN, or the LL enable; ordering follows helper calls.
    Returns (ok, ports that are configured unclocked).
    """
    text = blank_comments(code)
    marked = text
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

    return details
