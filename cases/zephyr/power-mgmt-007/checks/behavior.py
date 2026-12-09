"""Behavioral checks for system PM policy override."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, has_sleep_call, has_output_call
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments, function_bodies

GET = "pm_policy_state_lock_get"
PUT = "pm_policy_state_lock_put"
WORK = {"k_sleep", "k_msleep", "k_usleep", "k_busy_wait"}


def _blank_noise(code: str) -> str:
    """Blank comments and string-literal contents, preserving offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)


def _call_args(text: str, open_paren: int) -> str:
    """Text between the ``(`` at ``open_paren`` and its matching ``)``."""
    depth = 0
    for i in range(open_paren, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return text[open_paren + 1 : i]
    return text[open_paren + 1 :]


def _flow(code: str, depth: int = 3) -> list[tuple[str, str]]:
    """Lock and sleep calls in the order main() reaches them, helpers inlined.

    Each event is ``(api, args)``. Branches and loops are read in text order,
    which is the order a single pass through main's straight-line flow runs.
    """
    bodies = dict(function_bodies(code))
    targets = WORK | {GET, PUT}

    def walk(body: str, budget: int, seen: frozenset[str]) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for m in re.finditer(r"\b(\w+)\s*\(", body):
            name = m.group(1)
            if name in targets:
                out.append((name, _call_args(body, m.end() - 1)))
            elif budget > 0 and name in bodies and name not in seen:
                out.extend(walk(bodies[name], budget - 1, seen | {name}))
        return out

    if "main" in bodies:
        return walk(bodies["main"], depth, frozenset({"main"}))
    return []


def _work_inside_lock(events: list[tuple[str, str]]) -> bool:
    """Some lock_get is followed by real work (a finite sleep), then a lock_put."""
    for i, (api, _args) in enumerate(events):
        if api != GET:
            continue
        worked = False
        for api2, args2 in events[i + 1 :]:
            if api2 == PUT:
                if worked:
                    return True
                break
            if api2 in WORK and "K_FOREVER" not in args2:
                worked = True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PM policy lock lifecycle behavioral correctness."""
    details: list[CheckDetail] = []

    # Check 1: start and stop functions defined (or equivalent structure)
    has_start = bool(
        re.search(r"\b\w*(?:start|begin|acquire|enable)_\w*(?:network|active|activity)\w*\s*\(",
                  generated_code, re.IGNORECASE)
    )
    has_stop = bool(
        re.search(r"\b\w*(?:stop|end|release|disable)_\w*(?:network|active|activity)\w*\s*\(",
                  generated_code, re.IGNORECASE)
    )
    details.append(
        CheckDetail(
            check_name="start_stop_functions",
            passed=has_start and has_stop,
            expected="start_network_activity() and stop_network_activity() defined",
            actual=f"start={has_start} stop={has_stop}",
            check_type="exact_match",
        )
    )

    # Check 2: Lock not leaked — get and put counts must match
    get_count = generated_code.count("pm_policy_state_lock_get")
    put_count = generated_code.count("pm_policy_state_lock_put")
    details.append(
        CheckDetail(
            check_name="lock_not_leaked",
            passed=get_count == put_count and get_count >= 1,
            expected="lock_get() and lock_put() called equal number of times",
            actual=f"get={get_count} put={put_count}",
            check_type="constraint",
        )
    )

    # Check 3: pm_state_force NOT used (that forces transition, not prevention)
    has_state_force = scoped_contains(generated_code, 'pm_state_force', scope='code_only')
    details.append(
        CheckDetail(
            check_name="no_pm_state_force",
            passed=not has_state_force,
            expected="pm_state_force() NOT used (use lock_get for prevention)",
            actual="pm_state_force found (wrong API)" if has_state_force else "clean",
            check_type="constraint",
        )
    )

    # Check 4: Work done between lock and unlock
    # Pattern: lock_get ... (some code) ... lock_put
    between_lock = re.search(
        r"pm_policy_state_lock_get.*?pm_policy_state_lock_put",
        generated_code,
        re.DOTALL,
    )
    lock_section = between_lock.group(0) if between_lock else ""
    has_work_between = between_lock is not None and (
        has_sleep_call(lock_section) or has_output_call(lock_section)
    )
    details.append(
        CheckDetail(
            check_name="work_between_lock_and_unlock",
            passed=has_work_between,
            expected="Active work (k_sleep or printk) between lock_get and lock_put",
            actual="work found" if has_work_between else "no work between lock/unlock",
            check_type="constraint",
        )
    )

    # Check 4b: following main()'s call flow into the start/stop helpers,
    # the simulated network work (a finite sleep) runs after the lock is
    # taken and before it is released (CRITICAL: acquire before the active
    # period, release after). The text-order regex above only sees the
    # helper definitions, so it passes when main() calls them around nothing.
    blanked = _blank_noise(generated_code)
    events = _flow(blanked)
    work_inside = _work_inside_lock(events)
    details.append(
        CheckDetail(
            check_name="network_work_inside_lock",
            passed=work_inside,
            expected="main(): lock_get, then the network work (sleep), then lock_put",
            actual=f"flow: {[a for a, _ in events]}",
            check_type="constraint",
        )
    )

    # Check 4c: lock_put releases the same PM state lock_get took; releasing
    # a different state leaks the SUSPEND_TO_RAM lock.
    def _states(api: str) -> set[str]:
        return {
            re.sub(r"\s+", "", _call_args(blanked, m.end() - 1).split(",")[0])
            for m in re.finditer(rf"\b{api}\s*\(", blanked)
        }

    got, put = _states(GET), _states(PUT)
    same_state = bool(got) and got == put
    details.append(
        CheckDetail(
            check_name="lock_put_matches_get_state",
            passed=same_state,
            expected="pm_policy_state_lock_put releases the state lock_get took",
            actual=f"get={sorted(got)} put={sorted(put)}",
            check_type="constraint",
        )
    )

    # Check 5: Deep sleep prevention message printed
    has_message = bool(
        re.search(r"(deep sleep|network active|sleep prevent)", generated_code, re.IGNORECASE)
    )
    details.append(
        CheckDetail(
            check_name="status_message_printed",
            passed=has_message,
            expected="Status message printed indicating deep sleep state",
            actual="message found" if has_message else "no status message",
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
