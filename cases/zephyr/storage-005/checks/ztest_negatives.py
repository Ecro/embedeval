"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "entry_1_kept",
        "description": "the delete is skipped",
        "mutation": lambda code: code.replace("ret = nvs_delete(&fs, NVS_ID_A);", "ret = 0;"),
    },
    {
        "name": "entry_3_not_written",
        "description": "the third entry is never written",
        "mutation": lambda code: code.replace(
            "ret = nvs_write(&fs, NVS_ID_C, &val_c, sizeof(val_c));", "ret = 0;"
        ),
    },
    {
        "name": "wrong_entry_deleted",
        "description": "deletes entry 2 instead of 1",
        "mutation": lambda code: code.replace(
            "ret = nvs_delete(&fs, NVS_ID_A);", "ret = nvs_delete(&fs, NVS_ID_B);"
        ),
    },
    {
        "name": "same_values",
        "description": "entries 2 and 3 get the same value",
        "mutation": lambda code: code.replace(
            "uint32_t val_c = 0x33333333U;", "uint32_t val_c = 0x22222222U;"
        ),
    },
    {
        "name": "enospc_aborts",
        "description": "a full store (-ENOSPC) makes main() return an error",
        "mutation": lambda code: code.replace(
            "\t\t\tprintk(\"NVS full (ENOSPC) at id=%u, handled gracefully\\n\", id);\n"
            "\t\t\tbreak;",
            "\t\t\tprintk(\"NVS full (ENOSPC) at id=%u\\n\", id);\n\t\t\treturn ret;",
        ),
    },
]
