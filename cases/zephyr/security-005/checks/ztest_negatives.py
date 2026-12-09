"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "load_ignores_uid",
        "description": "always loads SECRET_UID",
        "mutation": lambda code: code.replace(
            "psa_ps_get(uid, 0, buf_size, buf, out_len);",
            "psa_ps_get(SECRET_UID, 0, buf_size, buf, out_len);",
        ),
    },
    {
        "name": "fixed_store_length",
        "description": "always stores SECRET_SIZE bytes",
        "mutation": lambda code: code.replace(
            "psa_ps_set(uid, len, data, PSA_STORAGE_FLAG_NONE);",
            "psa_ps_set(uid, SECRET_SIZE, data, PSA_STORAGE_FLAG_NONE);",
        ),
    },
    {
        "name": "write_once_flag",
        "description": "stores with PSA_STORAGE_FLAG_WRITE_ONCE, so overwrites fail",
        "mutation": lambda code: code.replace(
            "PSA_STORAGE_FLAG_NONE);", "PSA_STORAGE_FLAG_WRITE_ONCE);"
        ),
    },
    {
        "name": "missing_uid_reads_empty",
        "description": "a missing uid reports success with length 0",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"psa_ps_get failed: %d\\n\", status);\n\t\treturn -1;",
            "\t\t*out_len = 0;\n\t\treturn 0;",
        ),
    },
    {
        "name": "store_failure_ignored",
        "description": "secret_store() returns 0 even when psa_ps_set() fails",
        "mutation": lambda code: code.replace(
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"psa_ps_set failed: %d\\n\", status);\n"
            "\t\treturn -1;\n\t}",
            "\t(void)status;",
        ),
    },
]
