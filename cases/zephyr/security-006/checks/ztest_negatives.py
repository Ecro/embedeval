"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "exportable",
        "description": "usage includes PSA_KEY_USAGE_EXPORT",
        "mutation": lambda code: code.replace(
            "psa_set_key_usage_flags(&attrs, PSA_KEY_USAGE_ENCRYPT);",
            "psa_set_key_usage_flags(&attrs, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_EXPORT);",
        ),
    },
    {
        "name": "decrypt_allowed",
        "description": "usage includes PSA_KEY_USAGE_DECRYPT",
        "mutation": lambda code: code.replace(
            "psa_set_key_usage_flags(&attrs, PSA_KEY_USAGE_ENCRYPT);",
            "psa_set_key_usage_flags(&attrs, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT);",
        ),
    },
    {
        "name": "ecb_algorithm",
        "description": "key policy allows ECB instead of CBC",
        "mutation": lambda code: code.replace(
            "psa_set_key_algorithm(&attrs, PSA_ALG_CBC_NO_PADDING);",
            "psa_set_key_algorithm(&attrs, PSA_ALG_ECB_NO_PADDING);",
        ),
    },
    {
        "name": "no_usage_flags",
        "description": "no usage at all: the key cannot even encrypt",
        "mutation": lambda code: code.replace(
            "psa_set_key_usage_flags(&attrs, PSA_KEY_USAGE_ENCRYPT);",
            "psa_set_key_usage_flags(&attrs, 0);",
        ),
    },
    {
        "name": "import_unchecked",
        "description": "psa_import_key() failure is reported as success",
        "mutation": lambda code: code.replace(
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"psa_import_key failed: %d\\n\", status);"
            "\n\t\treturn -1;\n\t}",
            "\t(void)status;",
            1,
        ),
    },
]
