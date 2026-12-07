"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Guards the 2026-12-07 rewrite: the ISR is found as the function (other than
main and the work handler) that submits the work item, the handler as the
function k_work_init/K_WORK_DEFINE binds, sleeps accept k_msleep, and
init-before-ISR follows the call flow instead of whole-file offsets.
"""

import re

_THREE_ISR_CALLS = "\tisr_handler(NULL);\n\tisr_handler(NULL);\n\tisr_handler(NULL);\n"
_INIT = "\tk_work_init(&my_work, work_handler);\n"

NEGATIVES = [
    {
        "name": "isr_calls_handler_directly",
        "description": "the ISR runs the work handler inline instead of submitting it",
        "mutation": lambda code: code.replace(
            "\tk_work_submit(&my_work);\n", "\twork_handler(&my_work);\n"
        ),
        "must_fail": ["isr_submits_work"],
    },
    {
        "name": "non_atomic_counter",
        "description": "the ISR bumps the event counter with a plain ++ (racy)",
        "mutation": lambda code: code.replace(
            "\tatomic_inc(&isr_event_count);\n", "\tisr_event_count++;\n"
        ),
        "must_fail": ["atomic_counter_in_isr"],
    },
    {
        "name": "init_after_first_isr",
        "description": "k_work_init runs after the simulated interrupts already submitted the item",
        "mutation": lambda code: code.replace(_INIT, "").replace(
            _THREE_ISR_CALLS, _THREE_ISR_CALLS + _INIT
        ),
        "must_fail": ["init_before_isr_call"],
    },
    {
        "name": "no_drain_sleep",
        "description": "main() returns right after the interrupts; the work queue never gets to run",
        "mutation": lambda code: code.replace("\tk_sleep(K_MSEC(200));\n", ""),
        "must_fail": ["k_sleep_for_drain"],
    },
    {
        "name": "empty_work_handler",
        "description": "the deferred handler does nothing",
        "mutation": lambda code: re.sub(
            r"(static void work_handler\(struct k_work \*work\)\n\{).*?\n\}\n",
            r"\1\n\tARG_UNUSED(work);\n}\n",
            code,
            count=1,
            flags=re.S,
        ),
        "must_fail": ["work_handler_does_processing"],
    },
]
