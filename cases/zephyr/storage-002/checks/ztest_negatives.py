"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "wrong_key",
        "description": "saves under app/key instead of app/mykey",
        "mutation": lambda code: code.replace(
            '#define SETTINGS_KEY "app/mykey"', '#define SETTINGS_KEY "app/key"'
        ),
    },
    {
        "name": "never_saved",
        "description": "the save is skipped; load returns the stale value",
        "mutation": lambda code: code.replace(
            "ret = settings_save_one(SETTINGS_KEY, &save_val, sizeof(save_val));",
            "ret = 0;",
        ),
    },
    {
        "name": "handler_registered_late",
        "description": "settings_load() runs before the handler is registered",
        "mutation": lambda code: code.replace(
            "\tret = settings_register(&my_handler);\n\tif (ret < 0) {\n\t\tprintk(\"settings_register failed: %d\\n\", ret);\n\t\treturn ret;\n\t}\n",
            "",
        ).replace(
            "\tif (loaded_val == save_val) {",
            "\tsettings_register(&my_handler);\n\n\tif (loaded_val == save_val) {",
        ),
    },
    {
        "name": "wrong_value",
        "description": "saves 24 instead of 42",
        "mutation": lambda code: code.replace("uint32_t save_val = 42U;", "uint32_t save_val = 24U;"),
    },
]
