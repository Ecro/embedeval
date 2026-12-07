"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "handler_never_registered",
        "description": "a settings_handler is declared but never registered, so settings_load() restores nothing",
        "mutation": lambda code: code.replace("\t(void)settings_register(&counter_handler);\n", ""),
        "must_fail": ["handler_registered"],
    },
]
