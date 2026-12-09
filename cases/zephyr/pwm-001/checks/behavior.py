"""Behavioral checks for PWM LED brightness control application."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments
import re


_PERIOD_NS = 20000000


def _blank_noise(code: str) -> str:
    """Blank comments and string-literal contents, keeping every offset."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code
    )


def _split_args(text: str) -> list[str]:
    """Top-level comma-separated arguments of a call whose '(' precedes text."""
    args, depth, cur = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                args.append(cur.strip())
                return args
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
            continue
        cur += ch
    return args


def _pwm_set_args(blanked: str) -> list[list[str]]:
    return [
        _split_args(blanked[m.end():])
        for m in re.finditer(r"\bpwm_set_dt\s*\(", blanked)
    ]


def _stepped_vars(blanked: str) -> set[str]:
    """Variables incremented/decremented (the fade's moving value)."""
    names = set(re.findall(r"\b(\w+)\s*(?:\+=|-=|\+\+|--)", blanked))
    names |= set(re.findall(r"(?:\+\+|--)\s*(\w+)\b", blanked))
    names |= set(
        re.findall(r"\b(\w+)\s*=\s*\1\s*[-+]", blanked)
    )
    return names


def _numeric(code: str, expr: str, depth: int = 3) -> int | None:
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    m = re.fullmatch(r"(\d+)[uUlL]*", expr)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"PWM_MSEC\s*\(\s*(\d+)\s*\)", expr)
    if m:
        return int(m.group(1)) * 1000000
    m = re.fullmatch(r"PWM_USEC\s*\(\s*(\d+)\s*\)", expr)
    if m:
        return int(m.group(1)) * 1000
    if depth and re.fullmatch(r"\w+", expr):
        d = re.search(rf"#define\s+{re.escape(expr)}\s+([^\n]+)", code)
        if d:
            return _numeric(code, d.group(1), depth - 1)
        v = re.search(rf"\bconst\b[^;=]*\b{re.escape(expr)}\s*=\s*([^;]+);", code)
        if v:
            return _numeric(code, v.group(1), depth - 1)
    return None


def _is_period_expr(code: str, expr: str, period_names: set[str]) -> bool:
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    return expr in period_names or _numeric(code, expr) == _PERIOD_NS


def duty_bounded(code: str) -> tuple[bool, str]:
    """The pulse passed to pwm_set_dt() can never exceed the period.

    Accepted bounds: an explicit clamp of the duty variable to the period
    (assignment, MIN/min/CLAMP/clamp, or a ternary), a reassignment inside
    ``if (duty >(=) period)``, or the duty being a loop
    variable whose loop condition is ``duty <= period`` / ``duty < period``.
    A comparison that only flips the fade direction does not bound the value
    already computed.
    """
    blanked = _blank_noise(code)
    calls = _pwm_set_args(blanked)
    if not calls:
        return False, "no pwm_set_dt call"
    period_names: set[str] = set()
    for args in calls:
        if len(args) >= 3:
            period_names.add(args[1].strip())
    duties = {a[2].strip() for a in calls if len(a) >= 3}
    for duty in duties:
        if not re.fullmatch(r"\w+", duty):
            continue  # computed expression; cannot judge statically
        d = re.escape(duty)
        ok = False
        for m in re.finditer(rf"\b{d}\s*=\s*([^;=][^;]*);", blanked):
            rhs = m.group(1)
            if _is_period_expr(blanked, rhs, period_names) or re.search(
                r"\b(MIN|min|CLAMP|clamp|MIN_T|min_t)\s*\(", rhs
            ) or "?" in rhs:
                ok = True
            # scaled from the period: PERIOD * i / STEPS, (..) % (..)
            if re.search(r"[/%]", rhs) and any(
                _is_period_expr(blanked, tok, period_names)
                for tok in re.findall(r"\w+", rhs)
            ):
                ok = True
        # guard before stepping: if (duty + STEP > period) reverse
        for m in re.finditer(
            rf"\bif\s*\(\s*\(?\s*{d}\s*\+\s*\w+\s*\)?\s*>=?\s*(\w+(?:\s*\([^()]*\))?)", blanked
        ):
            if _is_period_expr(blanked, m.group(1), period_names):
                ok = True
        for m in re.finditer(
            rf"\b(?:for\s*\([^;]*;|while\s*\()\s*{d}\s*<=?\s*(\w+(?:\s*\([^()]*\))?)", blanked
        ):
            if _is_period_expr(blanked, m.group(1), period_names):
                ok = True
        # if (duty >(=) period) { duty = <anything>; }: reset or clamp
        for m in re.finditer(rf"\bif\s*\(\s*{d}\s*>=?\s*(\w+(?:\s*\([^()]*\))?)\s*\)\s*", blanked):
            if not _is_period_expr(blanked, m.group(1), period_names):
                continue
            pos = m.end()
            if blanked[pos:pos + 1] == "{":
                depth, end = 0, len(blanked)
                for i in range(pos, len(blanked)):
                    depth += {"{": 1, "}": -1}.get(blanked[i], 0)
                    if depth == 0:
                        end = i
                        break
            else:
                end = blanked.find(";", pos) + 1
            if re.search(rf"\b{d}\s*=(?!=)", blanked[pos:end]):
                ok = True
        if not ok:
            return False, f"no clamp/loop bound keeps {duty} <= period"
    return True, "bounded"


def period_arg_not_stepped(code: str) -> tuple[bool, str]:
    """pwm_set_dt(spec, period, pulse): the fading value is not the period."""
    blanked = _blank_noise(code)
    stepped = _stepped_vars(blanked)
    bad = [
        a[1] for a in _pwm_set_args(blanked)
        if len(a) >= 3 and a[1].strip() in stepped
    ]
    return not bad, f"stepped value passed as period: {bad}" if bad else "ok"


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PWM behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Device ready check before PWM operations (AI failure: missing this)
    has_ready_check = any(
        p in generated_code
        for p in ["pwm_is_ready_dt", "device_is_ready"]
    )
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready_check,
            expected="pwm_is_ready_dt() or device_is_ready() called before PWM operations",
            actual="present" if has_ready_check else "missing",
            check_type="constraint",
        )
    )

    # Check 2: Duty cycle bounded by period (AI failure: duty > period causes hardware error)
    # Look for guard comparisons: duty <= period, duty >= period with clamp, or capped duty
    has_duty_guard = any(
        p in generated_code
        for p in [
            ">= PWM_PERIOD",
            "<= PWM_PERIOD",
            "duty >= period",
            "duty <= period",
            "duty > period",
            "duty = period",
            "duty = PWM_PERIOD",
            "20000000",  # period constant — if used as bound it likely is clamped
        ]
    )
    details.append(
        CheckDetail(
            check_name="duty_bounded_by_period",
            passed=has_duty_guard,
            expected="Duty cycle clamped so it never exceeds the period",
            actual="guard present" if has_duty_guard else "no guard found",
            check_type="constraint",
        )
    )

    # Check 3: Varying duty cycle (fade up/down or stepped change)
    # Code must modify duty in a loop — look for += or -= on a duty variable
    import re
    has_varying_duty = bool(
        re.search(r'duty\w*\s*[+\-]?=', generated_code)
        or scoped_contains(generated_code, 'duty++', scope='code_only')
        or scoped_contains(generated_code, 'duty--', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="duty_cycle_varies",
            passed=has_varying_duty,
            expected="Duty cycle varied (incremented/decremented) in loop",
            actual="present" if has_varying_duty else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Sleep between steps (AI failure: no delay causing too-fast updates)
    has_sleep = any(p in generated_code for p in ["k_sleep", "k_msleep"])
    details.append(
        CheckDetail(
            check_name="sleep_between_steps",
            passed=has_sleep,
            expected="k_sleep or k_msleep between duty cycle steps",
            actual="present" if has_sleep else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Infinite loop present
    has_loop = any(p in generated_code for p in ["while (1)", "while(1)", "for (;;)", "for(;;)"])
    details.append(
        CheckDetail(
            check_name="infinite_loop_present",
            passed=has_loop,
            expected="Infinite loop for continuous brightness fade",
            actual="present" if has_loop else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: Period passed as nanoseconds to pwm_set_dt (not 0 or 1 which are wrong)
    # Heuristic: the literal 0 as period would be invalid; check that a non-trivial period is used
    pwm_set_pos = find_in_code(generated_code, "pwm_set_dt")
    has_nonzero_period = pwm_set_pos != -1 and scoped_contains(generated_code, 'pwm_set_dt(&', scope='code_only')
    details.append(
        CheckDetail(
            check_name="pwm_set_dt_called_with_args",
            passed=has_nonzero_period,
            expected="pwm_set_dt called with device pointer, period, and duty arguments",
            actual="called correctly" if has_nonzero_period else "missing or wrong form",
            check_type="constraint",
        )
    )

    # Check: pulse can never exceed the period (prompt: enforce duty <= period)
    bounded, why = duty_bounded(generated_code)
    details.append(CheckDetail(
        check_name="duty_clamped_to_period",
        passed=bounded,
        expected="duty clamped to the period, or loop bounded by duty <= period",
        actual=why,
        check_type="constraint",
    ))
    not_stepped, why = period_arg_not_stepped(generated_code)
    details.append(CheckDetail(
        check_name="period_argument_is_fixed",
        passed=not_stepped,
        expected="pwm_set_dt(spec, period, pulse) with the fixed period second",
        actual=why,
        check_type="constraint",
    ))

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
