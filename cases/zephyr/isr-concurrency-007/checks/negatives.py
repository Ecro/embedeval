"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_DISPATCH = "\tirq_offload(low_prio_isr,  NULL);\n\tirq_offload(high_prio_isr, NULL);\n"

NEGATIVES = [
    {
        "name": "sched_lock",
        "description": "the dispatch is wrapped in k_sched_lock()/k_sched_unlock()",
        "mutation": lambda code: code.replace(
            _DISPATCH, "\tk_sched_lock();\n" + _DISPATCH + "\tk_sched_unlock();\n", 1
        ),
        "must_fail": ["no_k_sched_lock"],
    },
    {
        "name": "loop_in_isr",
        "description": "a busy loop in low_prio_isr",
        "mutation": lambda code: code.replace(
            "\t/* Short, non-blocking work only */\n",
            "\tfor (volatile int i = 0; i < 100000; i++) {\n\t}\n",
            1,
        ),
        "must_fail": ["no_loops_in_isr"],
    },
    {
        "name": "high_called_directly",
        "description": "high_prio_isr is called directly from main (thread context)",
        "mutation": lambda code: code.replace(
            "\tirq_offload(high_prio_isr, NULL);", "\thigh_prio_isr(NULL);", 1
        ),
        "must_fail": ["isrs_dispatched_via_irq_offload"],
    },
]
