"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_INIT = (
    '\tret = settings_subsys_init();\n\tif (ret < 0) {\n'
    '\t\tprintk("settings_subsys_init failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n'
)
_REGISTER = (
    '\tret = settings_register(&my_handler);\n\tif (ret < 0) {\n'
    '\t\tprintk("settings_register failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n'
)

NEGATIVES = [
    {
        "name": "init_after_register",
        "description": "settings_register() runs before settings_subsys_init()",
        "mutation": lambda code: code.replace(
            _INIT + "\n" + _REGISTER, _REGISTER + "\n" + _INIT
        ),
        "must_fail": ["init_before_any_settings_call"],
    },
    {
        "name": "init_unchecked",
        "description": "settings_subsys_init() result ignored",
        "mutation": lambda code: code.replace(_INIT, "\t(void)settings_subsys_init();\n"),
        "must_fail": ["init_result_checked"],
    },
    {
        "name": "load_unchecked",
        "description": "settings_load() result ignored",
        "mutation": lambda code: code.replace(
            '\tret = settings_load();\n\tif (ret < 0) {\n'
            '\t\tprintk("settings_load failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n',
            "\t(void)settings_load();\n",
        ),
        "must_fail": ["load_result_checked"],
    },
    {
        "name": "save_failure_only_printed",
        "description": "a failed settings_save_one() is printed and main carries on",
        "mutation": lambda code: code.replace(
            'printk("settings_save_one failed: %d\\n", ret);\n\t\treturn ret;',
            'printk("settings_save_one failed: %d\\n", ret);',
        ),
        "must_fail": ["save_result_checked"],
    },
]
