"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    {
        "name": "fetch_swallows_i2c_error",
        "description": "sample_fetch logs the I2C read error but returns 0",
        "mutation": lambda code: code.replace(
            '\t\tLOG_ERR("Data register read failed: %d", ret);\n\t\treturn ret;',
            '\t\tLOG_ERR("Data register read failed: %d", ret);\n\t\treturn 0;',
            1,
        ),
        "must_fail": ["fetch_propagates_i2c_error"],
    },
    {
        "name": "fetch_error_unchecked",
        "description": "sample_fetch ignores the I2C read result and stores raw anyway",
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tLOG_ERR("Data register read failed: %d", ret);\n\t\treturn ret;\n\t}\n',
            "",
            1,
        ),
        "must_fail": ["fetch_propagates_i2c_error"],
    },
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "no_config_pointer",
        "description": "registration passes NULL config; init dereferences dev->config",
        "mutation": lambda code: code.replace(
            "\t\t\t      &my_sensor_cfg_0,\n", "\t\t\t      NULL,\n", 1
        ),
        "must_fail": ["registration_passes_config_pointer"],
    },
    {
        "name": "no_data_pointer",
        "description": "registration passes NULL data; sample_fetch writes dev->data",
        "mutation": lambda code: code.replace(
            "\t\t\t      &my_sensor_data_0,\n", "\t\t\t      NULL,\n", 1
        ),
        "must_fail": ["registration_passes_data_pointer"],
    },
]
