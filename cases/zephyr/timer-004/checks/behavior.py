"""Behavioral checks for delayed work item application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import eval_int_expr, scoped_contains, strip_comments


def _int_value(code: str, expr: str, depth: int = 0) -> int | None:
    """Integer value of ``expr`` with object-like #defines expanded."""
    if depth > 5:
        return None

    def expand(m: "re.Match[str]") -> str:
        body = re.search(
            rf"^\s*#\s*define\s+{m.group(0)}\s+([^\n]+)", code, re.MULTILINE
        )
        if not body:
            return m.group(0)
        value = _int_value(code, body.group(1), depth + 1)
        return m.group(0) if value is None else f"({value})"

    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr.strip())
    return eval_int_expr(re.sub(r"\b[A-Za-z_]\w*\b", expand, expr))


def _sleep_durations_ms(code: str) -> list[int]:
    """Durations of k_sleep(K_MSEC/K_SECONDS(..)) and k_msleep(..) calls, in ms."""
    clean = strip_comments(code)
    out = []
    pattern = (
        r"\bk_sleep\s*\(\s*K_(MSEC|SECONDS)\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)"
        r"|\bk_msleep\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)"
    )
    for m in re.finditer(pattern, clean):
        value = _int_value(clean, m.group(2) if m.group(1) else m.group(3))
        if value is not None:
            out.append(value * 1000 if m.group(1) == "SECONDS" else value)
    return out


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate delayed work item behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Uses k_work_schedule with K_MSEC(500) exactly
    has_500ms_schedule = bool(
        re.search(r"k_work_schedule\s*\([^,]+,\s*K_MSEC\s*\(\s*500\s*\)\s*\)", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="scheduled_with_500ms_delay",
            passed=has_500ms_schedule,
            expected="k_work_schedule() called with K_MSEC(500) delay",
            actual="correct" if has_500ms_schedule else "wrong delay or wrong function",
            check_type="exact_match",
        )
    )

    # Check 2: Worker function has correct k_work signature (struct k_work *)
    has_work_sig = bool(
        re.search(r"\w+\s*\(\s*struct\s+k_work\s*\*", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="worker_function_signature",
            passed=has_work_sig,
            expected="Worker function takes struct k_work * parameter",
            actual="correct" if has_work_sig else "wrong signature",
            check_type="exact_match",
        )
    )

    # Check 3: k_work_schedule used (not k_work_submit which doesn't support delay)
    # AI failure: calling k_work_submit for a delayed work item
    uses_schedule = scoped_contains(generated_code, 'k_work_schedule', scope='code_only')
    uses_submit_instead = (
        scoped_contains(generated_code, 'k_work_submit', scope='code_only') and not uses_schedule
    )
    details.append(
        CheckDetail(
            check_name="schedule_not_submit_for_delay",
            passed=uses_schedule and not uses_submit_instead,
            expected="k_work_schedule() used (not k_work_submit) for delayed execution",
            actual=(
                "correct" if uses_schedule
                else "uses k_work_submit which does not support delay"
            ),
            check_type="constraint",
        )
    )

    # Check 4: K_WORK_DELAYABLE_DEFINE or k_work_init_delayable used (not K_WORK_DEFINE)
    # AI failure: defining work with K_WORK_DEFINE then trying to schedule with delay
    uses_delayable_define = (
        scoped_contains(generated_code, 'K_WORK_DELAYABLE_DEFINE', scope='code_only')
        or scoped_contains(generated_code, 'k_work_init_delayable', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="delayable_work_type_used",
            passed=uses_delayable_define,
            expected="K_WORK_DELAYABLE_DEFINE or k_work_init_delayable for delayable work",
            actual="correct" if uses_delayable_define else "wrong work type - not delayable",
            check_type="constraint",
        )
    )

    # Check 5: Main waits long enough for work to execute (sleeps >= 500ms)
    # The duration is read as a value: K_MSEC(2000) failed the old
    # "[5-9] followed by digits" pattern, and k_msleep()/#defines were missed.
    sleeps = _sleep_durations_ms(generated_code)
    has_adequate_sleep = any(ms >= 500 for ms in sleeps)
    details.append(
        CheckDetail(
            check_name="main_waits_for_work",
            passed=has_adequate_sleep,
            expected="Main sleeps long enough for delayed work to execute",
            actual=f"sleeps (ms): {sleeps}" if sleeps else "sleep missing",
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
