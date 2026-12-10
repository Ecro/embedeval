"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "record_in_bss",
        "description": "crash_rec is a plain global: zeroed with .bss at every boot",
        "mutation": lambda code: code.replace(
            "__noinit struct crash_record crash_rec;", "struct crash_record crash_rec;"
        ),
        "must_fail": ["crash_rec_in_noinit_ram"],
    },
    {
        "name": "record_initialised",
        "description": "crash_rec has an initialiser, so the C runtime rewrites it at boot",
        "mutation": lambda code: code.replace(
            "__noinit struct crash_record crash_rec;",
            "struct crash_record crash_rec = { 0 };",
        ),
        "must_fail": ["crash_rec_in_noinit_ram"],
    },
]
