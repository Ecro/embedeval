"""Seeded bugs for security-005 (PSA Protected Storage), checked at L0/L3."""

NEGATIVES = [
    {
        "name": "reserved_uid_via_define",
        "description": "the UID passed through secret_store/secret_load is the reserved 0",
        "mutation": lambda code: code.replace("#define SECRET_UID  42U", "#define SECRET_UID  0U"),
        "must_fail": ["uid_not_zero"],
    },
    {
        "name": "reserved_uid_literal",
        "description": "main stores under a literal UID 0",
        "mutation": lambda code: code.replace(
            "secret_store(SECRET_UID, secret", "secret_store(0, secret"
        ),
        "must_fail": ["uid_not_zero"],
    },
    {
        "name": "init_result_ignored",
        "description": "psa_crypto_init() status ignored; the program carries on with an unusable PSA core",
        "mutation": lambda code: code.replace(
            "\tstatus = psa_crypto_init();\n\tif (status != PSA_SUCCESS) {\n"
            "\t\tprintk(\"PSA crypto init failed: %d\\n\", status);\n\t\treturn -1;\n\t}",
            "\tstatus = psa_crypto_init();\n\t(void)status;",
        ),
        "must_fail": ["psa_init_result_checked"],
    },
    {
        "name": "length_not_verified",
        "description": "main() never compares the retrieved length with the original",
        "mutation": lambda code: code.replace(
            "\tif (actual_length != sizeof(secret)) {\n"
            "\t\tprintk(\"PS FAILED: length mismatch %zu != %zu\\n\",\n"
            "\t\t       actual_length, sizeof(secret));\n\t\treturn -1;\n\t}\n\n",
            "",
        ),
        "must_fail": ["retrieved_length_verified"],
    },
]
