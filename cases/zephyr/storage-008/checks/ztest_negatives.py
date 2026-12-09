"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "writes_primary_in_place",
        "description": "no staging: the config goes straight to the primary id",
        "mutation": lambda code: code.replace(
            "ret = nvs_write(&nvs, CONFIG_ID_TEMP, new_cfg, sizeof(*new_cfg));",
            "ret = nvs_write(&nvs, CONFIG_ID_PRIMARY, new_cfg, sizeof(*new_cfg));",
        ).replace(
            "ret = nvs_read(&nvs, CONFIG_ID_TEMP, &verify_buf, sizeof(verify_buf));",
            "ret = nvs_read(&nvs, CONFIG_ID_PRIMARY, &verify_buf, sizeof(verify_buf));",
        ),
    },
    {
        "name": "temp_left_behind",
        "description": "the temp entry is not deleted after the commit",
        "mutation": lambda code: code.replace(
            "\tret = nvs_delete(&nvs, CONFIG_ID_TEMP);\n\tif (ret < 0) {\n\t\tprintk(\"nvs_delete temp failed",
            "\tret = 0;\n\tif (ret < 0) {\n\t\tprintk(\"nvs_delete temp failed",
        ),
    },
    {
        "name": "stale_temp_committed",
        "description": "a leftover temp entry is committed over the primary at startup",
        "mutation": lambda code: code.replace(
            "\t\tret = nvs_delete(&nvs, CONFIG_ID_TEMP);\n\t\tif (ret < 0) {\n\t\t\treturn ret;\n\t\t}\n\t}\n\treturn 0;",
            "\t\treturn config_commit(&cfg_read);\n\t}\n\treturn 0;",
        ),
    },
    {
        "name": "stale_temp_ignored",
        "description": "a leftover temp entry is left in place",
        "mutation": lambda code: code.replace(
            "\t\tret = nvs_delete(&nvs, CONFIG_ID_TEMP);\n\t\tif (ret < 0) {\n\t\t\treturn ret;\n\t\t}\n",
            "",
        ),
    },
    {
        "name": "mount_unchecked",
        "description": "config_init() ignores a failed nvs_mount() and returns 0",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n\t\tprintk(\"NVS mount failed: %d\\n\", ret);\n\t\treturn ret;\n\t}\n",
            "",
        ),
    },
]
