"""Behavioral checks for watchdog-fed-by-timer cascaded safety application."""

import ast
import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
    strip_comments,
)
from embedeval.models import CheckDetail
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code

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
    """Top-level argument texts of every ``api(...)`` call (comments stripped)."""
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


_TIMEOUT_SCALE_MS = {"K_SECONDS": 1000.0, "K_MSEC": 1.0, "K_USEC": 0.001, "K_MINUTES": 60000.0}


def _timeout_ms(code: str, arg: str, depth: int = 4) -> float | None:
    """Milliseconds of a k_timeout_t expression (K_SECONDS/K_MSEC/K_USEC/K_MINUTES)."""
    arg = arg.strip()
    match = re.fullmatch(r"(K_SECONDS|K_MSEC|K_USEC|K_MINUTES)\s*\((.*)\)", arg, re.DOTALL)
    if match:
        value = _eval_int(code, match.group(2))
        return None if value is None else value * _TIMEOUT_SCALE_MS[match.group(1)]
    if depth > 0 and re.fullmatch(r"[A-Za-z_]\w*", arg):
        body = _define_body(code, arg)
        if body:
            return _timeout_ms(code, body, depth - 1)
    return None



def _main_loop_feeds(code: str) -> bool:
    """main() reaches wdt_feed() from inside one of its loops (helpers followed)."""
    clean = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', strip_comments(code))
    bodies = dict(function_bodies(clean))
    main = bodies.get("main")
    if main is None:
        return False

    def reaches(text: str, budget: int, seen: frozenset) -> bool:
        for m in re.finditer(r"\b(\w+)\s*\(", text):
            name = m.group(1)
            if name == "wdt_feed":
                return True
            if budget > 0 and name in bodies and name not in seen:
                if reaches(bodies[name], budget - 1, seen | {name}):
                    return True
        return False

    for m in re.finditer(r"\b(?:for|while)\s*\(|\bdo\b", main):
        pos = m.end()
        if m.group(0) != "do":
            depth = 1
            while pos < len(main) and depth:
                depth += {"(": 1, ")": -1}.get(main[pos], 0)
                pos += 1
        rest = main[pos:].lstrip()
        start = len(main) - len(rest)
        if rest.startswith("{"):
            depth = 0
            for k in range(start, len(main)):
                depth += {"{": 1, "}": -1}.get(main[k], 0)
                if depth == 0:
                    break
            loop_body = main[start:k]
        else:
            loop_body = rest.split(";", 1)[0]
        if reaches(loop_body, 2, frozenset({"main"})):
            return True
    return False


def _window_min_values(code: str) -> list[int | None]:
    """window.min of every timeout config (designated, nested or positional)."""
    values = [
        _eval_int(code, m.group(1))
        for m in re.finditer(r"\bwindow\s*\.\s*min\s*=\s*([^,;}\n]+)", code)
    ]
    for m in re.finditer(r"\.\s*window\s*=\s*\{([^{}]*)\}", code):
        inner = m.group(1)
        named = re.search(r"\.\s*min\s*=\s*([^,}\n]+)", inner)
        if named:
            values.append(_eval_int(code, named.group(1)))
        elif not re.search(r"\.\s*\w+\s*=", inner) and "," in inner:
            values.append(_eval_int(code, inner.split(",")[0]))
    return values


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate cascaded safety behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Timer period < WDT timeout.
    # The period is the third k_timer_start() argument; it and window.max may be
    # literals, #define-d constants or constant expressions.
    code_nc = strip_comments(generated_code)
    max_values = [
        _eval_int(code_nc, m.group(1))
        for m in re.finditer(r"\.max\s*=\s*([^,}\n]+)", code_nc)
    ]
    max_values = [v for v in max_values if v is not None]
    periods = [
        _timeout_ms(code_nc, args[2])
        for args in _call_args(code_nc, "k_timer_start")
        if len(args) == 3
    ]
    period_ok = (
        bool(max_values)
        and bool(periods)
        and all(p is not None and 0 < p < min(max_values) for p in periods)
    )
    details.append(
        CheckDetail(
            check_name="timer_period_less_than_wdt_timeout",
            passed=period_ok,
            expected="Timer period < WDT window.max timeout",
            actual=(
                "satisfied"
                if period_ok
                else f"timer periods (ms) {periods} vs window.max {max_values}"
            ),
            check_type="constraint",
        )
    )

    # Check 1b: every feed lands after window.min. With a non-zero window
    # minimum, a timer whose first expiry (duration) or period is not longer
    # than window.min feeds too early, which resets the SoC just like a late
    # feed. Values are resolved (#defines, constant expressions, K_* macros).
    mins = [v for v in _window_min_values(code_nc) if v is not None and v > 0]
    feed_times = [
        _timeout_ms(code_nc, arg)
        for args in _call_args(code_nc, "k_timer_start")
        if len(args) == 3
        for arg in args[1:]
    ]
    early = [t for t in feed_times if t is not None and mins and t <= max(mins)]
    details.append(
        CheckDetail(
            check_name="window_min_below_feed_period",
            passed=not early,
            expected="timer duration and period both longer than any non-zero window.min",
            actual=(
                "ok"
                if not early
                else f"feeds at {early} ms land inside window.min {max(mins)} ms"
            ),
            check_type="constraint",
        )
    )

    # Check 2: wdt_install_timeout before wdt_setup
    install_pos = find_in_code(generated_code, "wdt_install_timeout")
    setup_pos = find_in_code(generated_code, "wdt_setup")
    order_ok = install_pos != -1 and setup_pos != -1 and install_pos < setup_pos
    details.append(
        CheckDetail(
            check_name="install_before_setup",
            passed=order_ok,
            expected="wdt_install_timeout called before wdt_setup",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: wdt_setup before k_timer_start
    timer_start_pos = find_in_code(generated_code, "k_timer_start")
    setup_before_timer = setup_pos != -1 and timer_start_pos != -1 and setup_pos < timer_start_pos
    details.append(
        CheckDetail(
            check_name="wdt_setup_before_timer_start",
            passed=setup_before_timer,
            expected="wdt_setup called before k_timer_start",
            actual="correct order" if setup_before_timer else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 4: WDT_FLAG_RESET_SOC used
    has_reset_flag = scoped_contains(generated_code, 'WDT_FLAG_RESET_SOC', scope='code_only')
    details.append(
        CheckDetail(
            check_name="reset_soc_flag",
            passed=has_reset_flag,
            expected="WDT_FLAG_RESET_SOC used",
            actual="present" if has_reset_flag else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() called for WDT device",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Cross-platform — no FreeRTOS APIs
    has_freertos = any(
        p in generated_code for p in ["xTimerCreate", "vTaskDelay", "xTaskCreate"]
    )
    details.append(
        CheckDetail(
            check_name="no_freertos_apis",
            passed=not has_freertos,
            expected="No FreeRTOS APIs (wrong RTOS)",
            actual="FreeRTOS API found" if has_freertos else "clean",
            check_type="constraint",
        )
    )

    # Check 7: wdt_feed is in timer callback, not main loop
    timer_cb_pattern = re.search(
        r'void\s+(\w+)\s*\(\s*struct\s+k_timer\s*\*', generated_code
    )
    if timer_cb_pattern:
        cb_body = extract_function_body(generated_code, timer_cb_pattern.group(1))
        feed_in_callback = cb_body is not None and "wdt_feed" in cb_body
    else:
        feed_in_callback = False
    details.append(
        CheckDetail(
            check_name="wdt_feed_in_timer_callback",
            passed=feed_in_callback,
            expected="wdt_feed called inside timer callback (not main loop)",
            actual="feed in callback" if feed_in_callback else "feed not found in timer callback",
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

    # Check: the main loop never feeds the watchdog itself ("only in the
    # timer callback") — a main-loop feed keeps the SoC alive even when the
    # timer that is supposed to prove liveness has stopped.
    loop_feeds = _main_loop_feeds(generated_code)
    details.append(CheckDetail(
        check_name="no_wdt_feed_in_main_loop",
        passed=not loop_feeds,
        expected="wdt_feed() not called from main()'s loop",
        actual="ok" if not loop_feeds else "main loop feeds the watchdog",
        check_type="constraint",
    ))

    return details
