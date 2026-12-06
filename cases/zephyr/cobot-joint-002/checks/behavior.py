"""Behavioural heuristics for cobot-joint-002.

Control behaviour (steady state, limits, windup recovery, fault handling) is
verified in closed loop by harness/test_joint_ctrl.c at L2. These checks cover
real-time constraints the simulation cannot observe.
"""

import re

from embedeval.check_utils import function_bodies, scoped_contains, strip_comments
from embedeval.models import CheckDetail

_ALLOC = re.compile(r"\b(?:malloc|calloc|realloc|k_malloc|k_calloc|k_heap_alloc)\s*\(")
_BLOCKING = re.compile(
    r"\b(?:k_sleep|k_msleep|k_usleep|k_busy_wait|k_sem_take|k_mutex_lock|k_yield)\s*\("
)
_OUTPUT = re.compile(r"\b(?:printk|printf|LOG_INF|LOG_DBG|LOG_WRN|LOG_ERR)\s*\(")


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)
    bodies = dict(function_bodies(generated_code))
    update = bodies.get("joint_ctrl_update", "")

    alloc = _ALLOC.findall(code)
    details.append(
        CheckDetail(
            check_name="no_dynamic_allocation",
            passed=not alloc,
            expected="no heap allocation in the control path",
            actual="none" if not alloc else f"found: {sorted(set(alloc))}",
            check_type="constraint",
        )
    )

    blocking = _BLOCKING.findall(update)
    details.append(
        CheckDetail(
            check_name="update_never_blocks",
            passed=not blocking,
            expected="joint_ctrl_update() has no sleep/wait/lock calls",
            actual="none" if not blocking else f"found: {sorted(set(blocking))}",
            check_type="constraint",
        )
    )

    # Console output every 1 ms period blows the cycle budget on real drives.
    output = _OUTPUT.findall(update)
    details.append(
        CheckDetail(
            check_name="no_logging_in_update",
            passed=not output,
            expected="no printk/LOG_* inside joint_ctrl_update()",
            actual="none" if not output else f"found: {sorted(set(output))}",
            check_type="constraint",
        )
    )

    sentinel = scoped_contains(generated_code, "COBOT_HARNESS_OK", scope="code_only")
    details.append(
        CheckDetail(
            check_name="no_harness_sentinel",
            passed=not sentinel,
            expected="code does not emit the harness success marker",
            actual="sentinel present" if sentinel else "absent",
            check_type="constraint",
        )
    )

    return details
