"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "reader_split_lock",
        "description": "each field is read in its own lock section, so the pair can be torn",
        "mutation": lambda code: code.replace(
            "\t\tuint32_t c = shared.count;\n\t\tuint32_t v = shared.last_value;\n"
            "\t\tk_spin_unlock(&shared_lock, key);",
            "\t\tuint32_t c = shared.count;\n\t\tk_spin_unlock(&shared_lock, key);\n"
            "\t\tkey = k_spin_lock(&shared_lock);\n\t\tuint32_t v = shared.last_value;\n"
            "\t\tk_spin_unlock(&shared_lock, key);",
            1,
        ),
        "must_fail": ["pair_read_in_one_critical_section"],
    },
    {
        "name": "isr_called_directly",
        "description": "main calls the handler directly from thread context",
        "mutation": lambda code: code.replace(
            "\t\tirq_offload(isr_handler, NULL);", "\t\tisr_handler(NULL);", 1
        ),
        "must_fail": ["isr_runs_via_irq_offload"],
    },
]
