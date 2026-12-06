"""Behavioural heuristics for cobot-joint-001.

State-machine correctness (transitions, statusword encoding, fault-reset edge,
brake interlock) is verified at runtime by harness/test_cia402.c. These checks
cover properties the harness cannot observe.
"""

import re

from embedeval.check_utils import function_bodies, scoped_contains, strip_comments
from embedeval.models import CheckDetail

_ALLOC = re.compile(r"\b(?:malloc|calloc|realloc|k_malloc|k_calloc|k_heap_alloc)\s*\(")
_BLOCKING = re.compile(
    r"\b(?:k_sleep|k_msleep|k_usleep|k_busy_wait|k_sem_take|k_mutex_lock)\s*\("
)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    # The drive state machine runs every PDO cycle; heap use there is a
    # real-time and fragmentation hazard.
    alloc = _ALLOC.findall(code)
    details.append(
        CheckDetail(
            check_name="no_dynamic_allocation",
            passed=not alloc,
            expected="no heap allocation in the drive state machine",
            actual="none" if not alloc else f"found: {sorted(set(alloc))}",
            check_type="constraint",
        )
    )

    # Controlword processing is called from the cyclic fieldbus context and
    # must return within the cycle.
    blocking = [
        name
        for name, body in function_bodies(generated_code)
        if name.startswith("cia402_") and _BLOCKING.search(body)
    ]
    details.append(
        CheckDetail(
            check_name="no_blocking_calls_in_api",
            passed=not blocking,
            expected="cia402_* functions never sleep or block",
            actual="none" if not blocking else f"blocking in: {blocking}",
            check_type="constraint",
        )
    )

    # Printing the harness' success marker would fake the runtime verdict.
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
