"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "init_touches_suspended_hw",
        "description": "reads WHO_AM_I in init() without powering the device (deps are suspended during init)",
        "mutation": lambda code: code.replace(
            "\tint err = pm_get(dev);\n\n\tif (err) {\n\t\treturn err;\n\t}\n"
            "\terr = xa3_read(dev, XA3_WHO_AM_I, &id, 1);\n\tpm_put(dev);\n",
            "\tint err = xa3_read(dev, XA3_WHO_AM_I, &id, 1);\n",
        ),
    },
    {
        "name": "config_only_at_probe",
        "description": "programs CTRL once in init() and not in pm_resume(): lost when the rail is cut",
        "mutation": lambda code: code.replace(
            "\treturn xa3_write(dev, XA3_CTRL, XA3_CTRL_ACTIVE);\n",
            "\tARG_UNUSED(dev);\n\treturn 0;\n",
        ).replace(
            "\terr = xa3_read(dev, XA3_WHO_AM_I, &id, 1);\n\tpm_put(dev);\n",
            "\terr = xa3_read(dev, XA3_WHO_AM_I, &id, 1);\n"
            "\tif (!err) {\n\t\terr = xa3_write(dev, XA3_CTRL, XA3_CTRL_ACTIVE);\n\t}\n"
            "\tpm_put(dev);\n",
        ),
    },
    {
        "name": "rail_not_a_dependency",
        "description": "declares only spi0 as a dependency, so the sensor rail is never switched on",
        "mutation": lambda code: code.replace(
            '{"spi0", "vdd_sens", NULL}', '{"spi0", NULL}'
        ),
    },
    {
        "name": "no_dependencies_declared",
        "description": "declares no deps: init() runs before spi0 when registered first",
        "mutation": lambda code: code.replace("\t.deps = xa3_deps,\n", ""),
    },
    {
        "name": "put_after_failed_get",
        "description": "balances a failed pm_get() with pm_put() (unbalanced put)",
        "mutation": lambda code: code.replace(
            "\t\treturn err; /* nothing was taken */\n",
            "\t\tpm_put(dev);\n\t\treturn err;\n",
        ),
    },
    {
        "name": "leaks_count_on_read_error",
        "description": "returns on a failed data read before pm_put(): rail stays on forever",
        "mutation": lambda code: code.replace(
            "\terr = xa3_read(dev, XA3_OUT_X_L, raw, sizeof(raw));\n\tpm_put(dev);\n"
            "\tif (err) {\n\t\treturn err;\n\t}\n",
            "\terr = xa3_read(dev, XA3_OUT_X_L, raw, sizeof(raw));\n"
            "\tif (err) {\n\t\treturn err;\n\t}\n\tpm_put(dev);\n",
        ),
    },
    {
        "name": "default_2g_range",
        "description": "runs the chip at its reset range of +-2 g (scaled consistently) instead of +-8 g",
        "mutation": lambda code: code.replace(
            "#define XA3_FS_8G 2u", "#define XA3_FS_8G 0u"
        ).replace("#define XA3_FS_MG 8000", "#define XA3_FS_MG 2000"),
    },
    {
        "name": "suspend_leaves_chip_running",
        "description": "no pm_suspend(): the chip keeps sampling while the rail is shared",
        "mutation": lambda code: code.replace("\t.pm_suspend = xa3_pm_suspend,\n", ""),
    },
    {
        "name": "resume_ignores_bus_error",
        "description": "pm_resume() ignores a failed CTRL write, so a reading of a powered-down chip returns 0",
        "mutation": lambda code: code.replace(
            "\treturn xa3_write(dev, XA3_CTRL, XA3_CTRL_ACTIVE);\n",
            "\t(void)xa3_write(dev, XA3_CTRL, XA3_CTRL_ACTIVE);\n\treturn 0;\n",
        ),
    },
    {
        "name": "big_endian_samples",
        "description": "assembles each axis high byte first",
        "mutation": lambda code: code.replace(
            "(raw[2 * i] | (raw[2 * i + 1] << 8))", "((raw[2 * i] << 8) | raw[2 * i + 1])"
        ),
    },
]
