"""Behavioral checks for ISR-to-thread k_msgq communication."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    check_no_isr_forbidden,
    extract_numeric,
    find_isr_bodies,
    function_bodies,
    has_sleep_call,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments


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
        new = re.sub(r"\b[A-Za-z_]\w*\b",
                     lambda m: f"({defines[m.group(0)]})" if m.group(0) in defines else m.group(0),
                     expr)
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
            if callee != entry and callee in bodies and _sk_prints(callee, bodies, depth - 1):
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
        re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?![\w(])[ \t]+(.+?)[ \t]*$", b, re.M)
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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate k_msgq behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: Message struct defined with at least one member (any type:
    # int32_t, uint16_t, float...). "struct x var = {" initialisers don't match.
    has_struct = bool(re.search(r"\bstruct\s*\w*\s*\{[^{}]*;", stripped))
    details.append(
        CheckDetail(
            check_name="message_struct_defined",
            passed=has_struct,
            expected="Message struct with data field defined",
            actual="present" if has_struct else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: K_MSGQ_DEFINE used with at least 4 slots
    # Use extract_numeric to resolve both literal digits and #define macros
    msgq_pat = r'K_MSGQ_DEFINE\s*\([^,]+,[^,]+,\s*(\w+)'
    slots_val = extract_numeric(generated_code, msgq_pat)
    adequate_slots = slots_val is not None and slots_val >= 4
    details.append(
        CheckDetail(
            check_name="msgq_adequate_depth",
            passed=adequate_slots,
            expected="K_MSGQ_DEFINE with >= 4 slots",
            actual=f"slots={slots_val if slots_val is not None else 'not found'}",
            check_type="constraint",
        )
    )

    # Check 3: k_msgq_put called (ISR produces data)
    has_put = scoped_contains(generated_code, 'k_msgq_put', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_msgq_put_called",
            passed=has_put,
            expected="k_msgq_put() called in ISR",
            actual="present" if has_put else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: k_msgq_get called (thread consumes data)
    has_get = scoped_contains(generated_code, 'k_msgq_get', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_msgq_get_called",
            passed=has_get,
            expected="k_msgq_get() called in consumer thread",
            actual="present" if has_get else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Consumer uses K_FOREVER in get (efficient blocking wait)
    get_forever = bool(re.search(
        r'k_msgq_get\s*\([^)]*K_FOREVER[^)]*\)', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="consumer_uses_k_forever",
            passed=get_forever,
            expected="k_msgq_get uses K_FOREVER in consumer thread (efficient blocking)",
            actual="present" if get_forever else "missing (may busy-poll)",
            check_type="constraint",
        )
    )

    # Check 6: k_sleep or k_msleep present in main (allows thread to run)
    has_sleep = has_sleep_call(generated_code)
    details.append(
        CheckDetail(
            check_name="k_sleep_in_main",
            passed=has_sleep,
            expected="k_sleep/k_msleep() in main to allow consumer thread to run",
            actual="present" if has_sleep else "missing (thread may never run)",
            check_type="constraint",
        )
    )

    # Check 7: k_msgq_put inside ISR uses K_NO_WAIT (never block in ISR)
    # LLM failure: calling k_msgq_put with K_FOREVER inside ISR will deadlock
    isr_bodies = find_isr_bodies(stripped)
    isr_msgq_put_blocks = False
    for body in isr_bodies:
        if "k_msgq_put" in body and "K_FOREVER" in body:
            isr_msgq_put_blocks = True
    details.append(
        CheckDetail(
            check_name="msgq_put_no_wait_in_isr",
            passed=not isr_msgq_put_blocks,
            expected="k_msgq_put inside ISR uses K_NO_WAIT (not K_FOREVER)",
            actual="correct" if not isr_msgq_put_blocks else "BUG: k_msgq_put with K_FOREVER in ISR deadlocks",
            check_type="constraint",
        )
    )

    # Check 8: No blocking/allocating APIs inside ISR bodies. printk is
    # ISR-safe in Zephyr and this prompt does not forbid printing, so it is
    # not a violation here (isr-concurrency-010's prompt does forbid it).
    isr_violations = [
        v for v in check_no_isr_forbidden(generated_code) if v != "printk"
    ]
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=len(isr_violations) == 0,
            expected="No k_malloc/k_mutex_lock/k_sleep/blocking calls inside ISR bodies",
            actual="clean" if not isr_violations else f"violations: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 9: The ISR must not purge the queue. On a full queue,
    # k_msgq_purge() throws away every message the consumer has not read yet
    # (and wakes blocked senders with -ENOMSG) just to fit one more sample.
    # Helpers called from the ISR are followed one level.
    helper_bodies = dict(function_bodies(stripped))
    isr_scope = list(isr_bodies)
    for body in isr_bodies:
        for name in re.findall(r"\b(\w+)\s*\(", body):
            if name in helper_bodies:
                isr_scope.append(helper_bodies[name])
    isr_purges = any(re.search(r"\bk_msgq_purge\s*\(", body) for body in isr_scope)
    details.append(
        CheckDetail(
            check_name="isr_does_not_purge_queue",
            passed=not isr_purges,
            expected="ISR drops one sample (new or oldest) on a full queue, never k_msgq_purge()",
            actual="clean" if not isr_purges else "ISR calls k_msgq_purge(): all buffered data lost",
            check_type="constraint",
        )
    )

    # Check 10: No cross-platform API contamination
    cross_platform = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_platform) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
            actual="clean" if not cross_platform else f"found: {[a for a, _ in cross_platform]}",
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
