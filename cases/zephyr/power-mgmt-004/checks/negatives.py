"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

Reference: cases/zephyr/power-mgmt-004/reference/main.c
"""

NEGATIVES = [
    {
        "name": "enable_ret_unchecked",
        "description": "pm_device_runtime_enable() result ignored: get/put run on a device without runtime PM",
        "mutation": lambda c: c.replace(
            "\tret = pm_device_runtime_enable(dev);\n\tif (ret < 0) {\n"
            "\t\tprintk(\"Failed to enable runtime PM: %d\\n\", ret);\n\t\treturn ret;\n\t}",
            "\t(void)pm_device_runtime_enable(dev);",
            1,
        ),
        "must_fail": ["runtime_pm_results_checked"],
    },
    {
        "name": "get_ret_unchecked",
        "description": "pm_device_runtime_get() result ignored: the device is used even if it did not resume",
        "mutation": lambda c: c.replace(
            "\tret = pm_device_runtime_get(dev);\n\tif (ret < 0) {\n"
            "\t\tprintk(\"Failed to get device: %d\\n\", ret);\n"
            "\t\tpm_device_runtime_disable(dev);\n\t\treturn ret;\n\t}",
            "\t(void)pm_device_runtime_get(dev);",
            1,
        ),
        "must_fail": ["runtime_pm_results_checked"],
    },
    {
        "name": "put_ret_unchecked",
        "description": "pm_device_runtime_put() result ignored",
        "mutation": lambda c: c.replace(
            "\tret = pm_device_runtime_put(dev);\n\tif (ret < 0) {\n"
            "\t\tprintk(\"Failed to put device: %d\\n\", ret);\n"
            "\t\tpm_device_runtime_disable(dev);\n\t\treturn ret;\n\t}",
            "\t(void)pm_device_runtime_put(dev);",
            1,
        ),
        "must_fail": ["runtime_pm_results_checked"],
    },
    {
        "name": "no_disable_on_success",
        "description": "runtime PM is disabled only in error branches, never after the put",
        "mutation": lambda c: c.replace(
            "\tret = pm_device_runtime_disable(dev);\n\tif (ret < 0) {\n"
            "\t\tprintk(\"Failed to disable runtime PM: %d\\n\", ret);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["runtime_pm_disabled_after_put"],
    },
    {
        "name": "default_returns_0",
        "description": "unsupported PM actions report success",
        "mutation": lambda c: c.replace("\tdefault:\n\t\treturn -ENOTSUP;", "\tdefault:\n\t\treturn 0;", 1),
        "must_fail": ["unsupported_action_rejected"],
    },
]
