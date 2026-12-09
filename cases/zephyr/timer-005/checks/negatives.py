"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "non_atomic_increment",
        "description": "mid counter incremented with a plain read-modify-write in the timer ISR",
        "mutation": lambda code: code.replace(
            "\tatomic_inc(&mid_count);", "\tmid_count = mid_count + 1;", 1
        ),
        "must_fail": ["atomics_only_via_atomic_api"],
    },
    {
        "name": "print_without_atomic_get",
        "description": "main() reads slow_count directly instead of through atomic_get()",
        "mutation": lambda code: code.replace(
            "(long)atomic_get(&slow_count));", "(long)slow_count);", 1
        ),
        "must_fail": ["atomics_only_via_atomic_api"],
    },
]
