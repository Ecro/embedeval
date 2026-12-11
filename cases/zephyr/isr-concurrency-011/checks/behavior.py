"""Behavioral checks for ISR stack overflow protection."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import blank_comments, function_bodies
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals


# --- safety rules (seeded-bug audit 2026-12, round 2): thread stack size ---
#
# A thread that formats output with printk/printf/LOG_* needs a few hundred
# bytes of stack for the cbprintf call chain alone; Zephyr's idle thread, which
# never prints, already gets CONFIG_IDLE_STACK_SIZE (256-320 bytes). A printing
# thread with a stack below 256 bytes overflows on real targets (native_sim runs
# threads on host stacks, so L2 cannot see it). The floor is deliberately low:
# every stored answer uses 512 or more, and an expression that does not
# resolve to a number (CONFIG_MAIN_STACK_SIZE, sizeof(...)) is not judged.

_STACK_FLOOR = 256
_OUTPUT_CALL = re.compile(
    r"\b(?:printk|printf|puts|LOG_(?:INF|ERR|WRN|DBG)|LOG_HEXDUMP_\w+)\s*\("
)
_C_CAST = re.compile(
    r"\(\s*(?:const\s+)?(?:unsigned\s+|signed\s+)?"
    r"(?:u?int(?:8|16|32|64)?_t|size_t|int|long|unsigned)\s*\)"
)


def _sk_noise_blanked(code: str) -> str:
    def _b(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', _b, code)


def _sk_args(code: str, open_paren: int) -> list[str]:
    args, depth, cur = [], 0, open_paren + 1
    for i in range(open_paren, len(code)):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
            if depth == 0:
                args.append(code[cur:i].strip())
                return args
        elif code[i] == "," and depth == 1:
            args.append(code[cur:i].strip())
            cur = i + 1
    return args


def _sk_value(expr: str, defines: dict[str, str]) -> int | None:
    """Integer value of a constant size expression; None if it does not resolve."""
    for _ in range(8):
        new = re.sub(
            r"\b[A-Za-z_]\w*\b",
            lambda m: (
                f"({defines[m.group(0)]})" if m.group(0) in defines else m.group(0)
            ),
            expr,
        )
        if new == expr:
            break
        expr = new
    expr = _C_CAST.sub(" ", expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    expr = re.sub(r"0[xX][0-9a-fA-F]+", lambda m: str(int(m.group(0), 16)), expr)
    if not re.fullmatch(r"[\s\d()+*/-]+", expr) or not re.search(r"\d", expr):
        return None
    tokens = re.findall(r"\d+|[()+*/-]", expr)
    pos = 0

    def atom() -> int:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            val = add()
            pos += 1  # ')'
            return val
        if tok == "-":
            return -atom()
        return int(tok)

    def mul() -> int:
        nonlocal pos
        val = atom()
        while pos < len(tokens) and tokens[pos] in "*/":
            op = tokens[pos]
            pos += 1
            rhs = atom()
            val = val * rhs if op == "*" else val // rhs
        return val

    def add() -> int:
        nonlocal pos
        val = mul()
        while pos < len(tokens) and tokens[pos] in "+-":
            op = tokens[pos]
            pos += 1
            rhs = mul()
            val = val + rhs if op == "+" else val - rhs
        return val

    try:
        val = add()
    except (IndexError, ValueError, ZeroDivisionError):
        return None
    return val if pos == len(tokens) else None


def _sk_prints(entry: str, bodies: dict[str, str], depth: int = 2) -> bool:
    body = bodies.get(entry)
    if body is None:
        return False
    if _OUTPUT_CALL.search(body):
        return True
    if depth > 0:
        for callee in set(re.findall(r"\b(\w+)\s*\(", body)):
            if (
                callee != entry
                and callee in bodies
                and _sk_prints(callee, bodies, depth - 1)
            ):
                return True
    return False


def undersized_printing_stacks(code: str) -> list[str]:
    """Stacks below _STACK_FLOOR bytes that belong to a thread which prints.

    K_THREAD_DEFINE names its entry directly; a K_THREAD_STACK_DEFINE /
    K_KERNEL_STACK_DEFINE stack is matched to the k_thread_create() that uses
    it. Stacks whose thread cannot be identified are not judged.
    """
    b = _sk_noise_blanked(code)
    defines = dict(
        re.findall(
            r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?![\w(])[ \t]+(.+?)[ \t]*$", b, re.M
        )
    )
    bodies = dict(function_bodies(code))
    creates: dict[str, str] = {}
    for m in re.finditer(r"\bk_thread_create\s*\(", b):
        args = _sk_args(b, m.end() - 1)
        if len(args) >= 4:
            stack = re.sub(r"[&\s]|\[\s*\w*\s*\]", "", args[1])
            creates[stack] = args[3].lstrip("&").strip()
    stacks: list[tuple[str, str, str]] = []  # (stack, size expr, entry)
    for m in re.finditer(r"\bK_THREAD_DEFINE\s*\(", b):
        args = _sk_args(b, m.end() - 1)
        if len(args) >= 3:
            stacks.append((args[0], args[1], args[2]))
    for m in re.finditer(r"\bK_(?:THREAD|KERNEL)_STACK(?:_ARRAY)?_DEFINE\s*\(", b):
        args = _sk_args(b, m.end() - 1)
        if len(args) >= 2 and args[0] in creates:
            stacks.append((args[0], args[-1], creates[args[0]]))
    bad = []
    for stack, size_expr, entry in stacks:
        size = _sk_value(size_expr, defines)
        if size is not None and size < _STACK_FLOOR and _sk_prints(entry, bodies):
            bad.append(f"{stack}={size}")
    return bad


def _isr_callback_bodies(code: str) -> list[str]:
    """Bodies of the interrupt-side callback(s).

    The callback is whatever gpio_init_callback()/IRQ_CONNECT() registers —
    models name it ``adc_ready_cb``, ``data_ready_isr``, ... — plus, for
    programs that call it directly, any function whose name ends in
    callback/cb/isr/irq/handler. main() and thread entry points (functions
    handed to k_thread_create/K_THREAD_DEFINE) are never the ISR.
    """
    text = strip_comments(code)
    registered = set(re.findall(r"\bgpio_init_callback\s*\(\s*[^,]+,\s*(\w+)", text))
    registered |= set(re.findall(r"\bIRQ_CONNECT\s*\([^,]+,[^,]+,\s*(\w+)", text))
    threads = set(re.findall(r"\bk_thread_create\s*\((?:[^,]+,){3}\s*(\w+)", text))
    threads |= set(re.findall(r"\bK_THREAD_DEFINE\s*\((?:[^,]+,){2}\s*(\w+)", text))
    bodies = []
    for name, body in function_bodies(strip_string_literals(code)):
        if name == "main" or name in threads:
            continue
        if name in registered or re.search(
            r"(?:callback|_cb|isr|irq|handler)$", name, re.IGNORECASE
        ):
            bodies.append(body)
    return bodies


def _args(code: str, api: str) -> list[list[str]]:
    """Top-level argument texts of every ``api(...)`` occurrence."""
    calls = []
    for match in re.finditer(rf"\b{re.escape(api)}\s*\(", code):
        depth, args, cur = 1, [], ""
        for ch in code[match.end() :]:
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


def _interrupt_source(code: str) -> str | None:
    """How the data-ready interrupt is configured, or None.

    Accepted: a GPIO pin interrupt (callback added + pin interrupt
    configured), a connected IRQ, or a started k_timer / irq_offload() whose
    handler runs the GPIO callback in interrupt context (directly, or through
    the ``handler`` member of the gpio_callback it was registered in).
    Calling the callback directly from main() or a thread configures no
    interrupt.
    """
    text = strip_string_literals(strip_comments(code))
    if re.search(r"\bgpio_add_callback(?:_dt)?\s*\(", text) and re.search(
        r"\bgpio_pin_interrupt_configure(?:_dt)?\s*\(", text
    ):
        return "gpio pin interrupt"
    if re.search(
        r"\b(?:IRQ_CONNECT|IRQ_DIRECT_CONNECT|irq_connect_dynamic)\s*\(", text
    ):
        return "connected IRQ"
    bodies = dict(function_bodies(text))
    callbacks = {a[1] for a in _args(text, "gpio_init_callback") if len(a) > 1}
    callbacks |= {
        name
        for name in bodies
        if re.search(r"(?:callback|_cb|isr|irq|handler)$", name, re.IGNORECASE)
    }
    # struct gpio_callback objects set up by gpio_init_callback(&cb, fn, ...):
    # calling ``cb.handler(...)`` / ``cb->handler(...)`` dispatches to fn.
    cb_structs = {
        re.sub(r"[&\s()]", "", a[0])
        for a in _args(text, "gpio_init_callback")
        if len(a) > 1
    }

    def runs_callback(name: str, depth: int = 2) -> bool:
        if name in callbacks:
            return True
        body = bodies.get(name, "")
        if any(
            m.group(1) in cb_structs
            for m in re.finditer(r"\b(\w+)\s*(?:\.|->)\s*handler\s*\(", body)
        ):
            return True
        return depth > 0 and any(
            runs_callback(call, depth - 1)
            for call in re.findall(r"\b(\w+)\s*\(", body)
            if call in bodies and call != name
        )

    timers = {a[1] for a in _args(text, "K_TIMER_DEFINE") if len(a) > 1}
    timers |= {a[1] for a in _args(text, "k_timer_init") if len(a) > 1}
    if re.search(r"\bk_timer_start\s*\(", text) and any(
        runs_callback(t) for t in timers
    ):
        return "timer interrupt"
    if any(
        a and runs_callback(re.sub(r"[&\s]", "", a[0]))
        for a in _args(text, "irq_offload")
    ):
        return "irq_offload"
    return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate stack protection in ISR-driven data collection."""
    details: list[CheckDetail] = []

    # Check 1: Stack size explicitly defined (not default)
    has_stack_define = (
        bool(
            re.search(
                r"K_THREAD_STACK_DEFINE\s*\(",
                generated_code,
            )
        )
        or bool(
            re.search(
                r"#define\s+\w*(?:STACK|stack)\w*\s+\d+",
                generated_code,
            )
        )
        or bool(
            re.search(
                r"K_THREAD_DEFINE\s*\([^,]+,\s*(?:\d+|[A-Z_]+)",
                generated_code,
            )
        )
    )
    details.append(
        CheckDetail(
            check_name="stack_size_explicitly_defined",
            passed=has_stack_define,
            expected="Thread stack size explicitly defined (not relying on default)",
            actual="present"
            if has_stack_define
            else "MISSING (stack size not explicitly set)",
            check_type="constraint",
        )
    )

    # Check 2: CONFIG_STACK_SENTINEL or stack canary protection mentioned/configured
    # Comments and string literals excluded: "/* CONFIG_STACK_SENTINEL=y */" or
    # printk("... K_THREAD_STACK_SIZEOF ...") configures nothing.
    has_stack_protection = any(
        scoped_contains(generated_code, s, scope="stripped")
        for s in [
            "CONFIG_STACK_SENTINEL",
            "CONFIG_STACK_CANARIES",
            "CONFIG_HW_STACK_PROTECTION",
            "CONFIG_MPU_STACK_GUARD",
            "K_THREAD_STACK_SIZEOF",
            "k_thread_stack_space_get",
            "CONFIG_THREAD_STACK_INFO",
        ]
    )
    details.append(
        CheckDetail(
            check_name="stack_overflow_protection_configured",
            passed=has_stack_protection,
            expected="Stack overflow protection configured (SENTINEL, canary, or MPU guard)",
            actual="present"
            if has_stack_protection
            else "MISSING (no stack overflow detection mechanism)",
            check_type="constraint",
        )
    )

    # Check 3: ISR uses semaphore (not mutex) for signaling
    # Extract ISR function body and verify k_sem_give is inside it
    isr_bodies = _isr_callback_bodies(generated_code)
    has_sem_give_in_callback = any(
        re.search(r"\bk_sem_give\s*\(", body) for body in isr_bodies
    )
    details.append(
        CheckDetail(
            check_name="isr_signals_via_semaphore",
            passed=has_sem_give_in_callback,
            expected="ISR/callback uses k_sem_give (not mutex) to signal thread",
            actual="present"
            if has_sem_give_in_callback
            else "MISSING (ISR should use k_sem_give for thread signaling)",
            check_type="constraint",
        )
    )

    # Check 3b: the processing thread WAITS on the semaphore the ISR gives:
    # some k_sem_take() on that semaphore with a blocking timeout (anything
    # but K_NO_WAIT). Sleeping and polling instead leaves the signal unused.
    given = {
        m.group(1)
        for body in isr_bodies
        for m in re.finditer(r"\bk_sem_give\s*\(\s*&?\s*([\w.\->]+)", body)
    }
    clean = strip_string_literals(strip_comments(generated_code))
    waited = {
        m.group(1)
        for m in re.finditer(
            r"\bk_sem_take\s*\(\s*&?\s*([\w.\->]+)\s*,\s*([^)]*\)?)", clean
        )
        if not re.match(r"\s*K_NO_WAIT\b", m.group(2))
    }
    thread_waits = bool(given & waited)
    details.append(
        CheckDetail(
            check_name="thread_waits_on_isr_semaphore",
            passed=thread_waits,
            expected="processing thread blocks in k_sem_take() on the semaphore the ISR gives",
            actual="present"
            if thread_waits
            else "semaphore given by the ISR is never waited on",
            check_type="constraint",
        )
    )

    # Check 4: No forbidden APIs in ISR (no malloc, no mutex lock, no sleep)
    # Same callback bodies as check 3 (brace-matched, comments/strings blanked)
    forbidden_in_isr = [
        "k_mutex_lock",
        "k_sleep",
        "k_msleep",
        "malloc",
        "k_malloc",
        "printk",
    ]
    has_forbidden = any(
        re.search(rf"\b{api}\s*\(", body)
        for body in isr_bodies
        for api in forbidden_in_isr
    )

    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=not has_forbidden,
            expected="No blocking/allocating calls in ISR body",
            actual="clean"
            if not has_forbidden
            else "FORBIDDEN API in ISR (mutex/sleep/malloc/printk)",
            check_type="constraint",
        )
    )

    # Check 5: Ring buffer or bounded buffer for ISR data
    has_ring_buf = any(
        s in generated_code
        for s in [
            "ring_buf",
            "RING_BUF",
            "head",
            "tail",
            "write_idx",
            "read_idx",
            "wr_idx",
            "rd_idx",
        ]
    )
    details.append(
        CheckDetail(
            check_name="bounded_buffer_for_isr_data",
            passed=has_ring_buf,
            expected="Ring buffer or bounded buffer for ISR data collection",
            actual="present"
            if has_ring_buf
            else "MISSING (ISR data needs bounded buffer)",
            check_type="constraint",
        )
    )

    # Check 6: The interrupt is configured (prompt: "Configure the interrupt"),
    # not simulated by calling the callback from main() or a thread.
    source = _interrupt_source(generated_code)
    details.append(
        CheckDetail(
            check_name="interrupt_source_configured",
            passed=source is not None,
            expected="GPIO interrupt (add callback + pin interrupt), IRQ_CONNECT, or a "
            "timer/irq_offload handler that runs the callback in interrupt context",
            actual=source or "callback only called directly — no interrupt configured",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
            actual="clean"
            if not cross_plat
            else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    # Safety rule: a printing thread needs a real stack (see _STACK_FLOOR)
    small_stacks = undersized_printing_stacks(generated_code)
    details.append(
        CheckDetail(
            check_name="printing_thread_stack_not_tiny",
            passed=not small_stacks,
            expected=f"stack of every printing thread >= {_STACK_FLOOR} bytes",
            actual="ok" if not small_stacks else f"undersized: {small_stacks}",
            check_type="constraint",
        )
    )

    return details
