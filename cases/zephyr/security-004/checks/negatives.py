"""Seeded safety-rule violations the L3 checks (checks/behavior.py) must catch.

Each mutation applies to reference/main.c; every check in must_fail has to
fail on the mutated code (tests/test_negatives.py).
"""

NEGATIVES = [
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
        "name": "secret_error_leaks_operation",
        "description": "the secret-input error path returns without psa_key_derivation_abort()",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"HKDF secret input failed: %d\\n\", status);\n"
            "\t\tpsa_key_derivation_abort(&op);\n",
            "\t\tprintk(\"HKDF secret input failed: %d\\n\", status);\n",
        ),
        "must_fail": ["abort_on_every_error_exit"],
    },
    {
        "name": "derive_16_bytes",
        "description": "main() derives only 16 bytes instead of a 32-byte key",
        "mutation": lambda code: code.replace(
            "derived_key, sizeof(derived_key)) != 0) {", "derived_key, 16) != 0) {", 1
        ),
        "must_fail": ["main_derives_32_byte_key"],
    },
]
