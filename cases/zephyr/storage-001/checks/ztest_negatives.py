"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "get_ignores_id",
        "description": "always reads NVS_ID instead of the requested id",
        "mutation": lambda code: code.replace(
            "nvs_read(&fs, id, value", "nvs_read(&fs, NVS_ID, value"
        ),
    },
    {
        "name": "short_read",
        "description": "reads only 2 of the 4 bytes and reports success",
        "mutation": lambda code: code.replace(
            "ssize_t ret = nvs_read(&fs, id, value, sizeof(*value));",
            "ssize_t ret = nvs_read(&fs, id, value, sizeof(uint16_t));\n"
            "\tif (ret > 0) {\n\t\tret = sizeof(*value);\n\t}",
        ),
    },
    {
        "name": "missing_id_reads_as_zero",
        "description": "a never-written id reports success instead of -ENOENT",
        "mutation": lambda code: code.replace(
            "\t\treturn (int)ret; /* -ENOENT when the id was never written */",
            "\t\t*value = 0;\n\t\treturn 0;",
        ),
    },
    {
        "name": "put_does_not_write",
        "description": "put returns success without writing to flash",
        "mutation": lambda code: code.replace(
            "ssize_t ret = nvs_write(&fs, id, &value, sizeof(value));",
            "ssize_t ret = 0;\n\t(void)id;\n\t(void)value;",
        ),
    },
    {
        "name": "nvs_not_mounted",
        "description": "init reports success without mounting",
        "mutation": lambda code: code.replace(
            "\treturn nvs_mount(&fs);", "\treturn 0;"
        ),
    },
    {
        "name": "short_item_read_ok",
        "description": "a stored item shorter than 4 bytes is reported as success",
        "mutation": lambda code: code.replace(
            "\tif (ret != sizeof(*value)) {\n\t\treturn -EIO;\n\t}\n", ""
        ),
    },
]
