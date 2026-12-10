"""Behavioral checks for wake timer from deep sleep."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import scoped_contains

_WAITS = r"\b(?:k_sleep|k_msleep|k_usleep|k_sem_take|k_event_wait|k_poll|k_condvar_wait|k_msgq_get|k_fifo_get|k_timer_status_sync)\s*\("


def _blocks_after_force(code: str) -> bool:
    """main blocks between pm_state_force() and the post-wakeup k_timer_stop().

    pm_state_force() only records the state for the next idle entry
    (subsys/pm/pm.c); the system enters it only once the caller blocks. With
    no wait in between, "Returned from deep sleep" prints at once and the
    timer is stopped before it can fire.
    """
    b = blank_comments(code)
    b = re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), b)
    bodies = dict(function_bodies(b))
    waiting = {n for n, body in bodies.items() if re.search(_WAITS, body)}
    forcing = {n for n, body in bodies.items() if re.search(r"\bpm_state_force\s*\(", body)}
    force_call = re.compile(
        r"\b(?:" + "|".join(re.escape(n) for n in sorted(forcing | {"pm_state_force"})) + r")\s*\("
    )
    for _name, body in bodies.items():
        for f in force_call.finditer(body):
            # The last k_timer_stop() is the post-wakeup cleanup; an earlier
            # one belongs to the pm_state_force() failure branch.
            stops = list(re.compile(r"\bk_timer_stop\s*\(").finditer(body, f.end()))
            seg = body[f.end():stops[-1].start() if stops else len(body)]
            if re.search(_WAITS, seg):
                return True
            if any(re.search(rf"\b{re.escape(w)}\s*\(", seg) for w in waiting):
                return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate wakeup timer ordering and correctness."""
    details: list[CheckDetail] = []

    # Check 1: Timer started BEFORE pm_state_force
    # LLM failure: starting timer after requesting PM state (timer never fires before sleep)
    # Follow the call flow (a helper holding pm_state_force() may be defined
    # above main); comments and strings are ignored.
    timer_before_force = ordered_in_call_flow(
        generated_code, ["k_timer_start"], ["pm_state_force"]
    )
    details.append(
        CheckDetail(
            check_name="timer_started_before_pm_force",
            passed=timer_before_force,
            expected="k_timer_start() called BEFORE pm_state_force() (arm before sleep)",
            actual="correct order" if timer_before_force else "wrong order (timer after sleep!)",
            check_type="constraint",
        )
    )

    # Check 2: Timer initialized with k_timer_init
    has_timer_init = scoped_contains(generated_code, 'k_timer_init', scope='code_only')
    details.append(
        CheckDetail(
            check_name="timer_initialized",
            passed=has_timer_init,
            expected="k_timer_init() called to initialize wakeup timer",
            actual="present" if has_timer_init else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: Timer callback defined
    callback_match = re.search(
        r"void\s+\w*(?:wakeup|timer|cb|callback|wake)\w*\s*\(\s*struct\s+k_timer\s*\*",
        generated_code,
        re.IGNORECASE,
    )
    has_callback = callback_match is not None
    details.append(
        CheckDetail(
            check_name="timer_callback_defined",
            passed=has_callback,
            expected="Timer callback function defined",
            actual="present" if has_callback else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: k_timer_stop called after wakeup (cleanup)
    has_timer_stop = scoped_contains(generated_code, 'k_timer_stop', scope='code_only')
    details.append(
        CheckDetail(
            check_name="timer_stopped_after_wakeup",
            passed=has_timer_stop,
            expected="k_timer_stop() called after wakeup to clean up",
            actual="present" if has_timer_stop else "missing",
            check_type="constraint",
        )
    )

    # Check 5: After-wakeup message printed
    has_wakeup_msg = bool(
        re.search(r"(return|wakeup|wake|resumed|awake)", generated_code, re.IGNORECASE)
    ) and scoped_contains(generated_code, 'printk', scope='code_only')
    details.append(
        CheckDetail(
            check_name="wakeup_message_printed",
            passed=has_wakeup_msg,
            expected="Message printed after returning from deep sleep",
            actual="present" if has_wakeup_msg else "missing",
            check_type="constraint",
        )
    )

    # Check 6: main blocks after pm_state_force() so the forced state is entered
    blocks = _blocks_after_force(generated_code)
    details.append(CheckDetail(
        check_name="blocks_after_pm_force",
        passed=blocks,
        expected="after pm_state_force(), main blocks (k_sleep / k_sem_take ...) before the wakeup print and k_timer_stop()",
        actual="blocks" if blocks else "no wait between pm_state_force() and k_timer_stop() — deep sleep never entered while the timer is armed",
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
