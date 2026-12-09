"""Seeded bugs the static checks (checks/behavior.py) must catch.

Runtime-observable bugs live in checks/ztest_negatives.py; these are the ones
the hidden suite cannot provoke (the suite initialises PSA itself).
"""

NEGATIVES = [
    {
        "name": "init_unchecked",
        "description": "psa_crypto_init() status ignored: keys imported into an uninitialised PSA core",
        "mutation": lambda code: code.replace(
            "\tstatus = psa_crypto_init();\n\tif (status != PSA_SUCCESS) {\n"
            "\t\tprintk(\"psa_crypto_init failed: %d\\n\", status);\n\t\treturn -1;\n\t}",
            "\tstatus = psa_crypto_init();\n\t(void)status;",
            1,
        ),
        "must_fail": ["init_result_checked"],
    },
    {
        "name": "init_result_discarded",
        "description": "psa_crypto_init() called as a bare statement",
        "mutation": lambda code: code.replace(
            "\tstatus = psa_crypto_init();\n\tif (status != PSA_SUCCESS) {\n"
            "\t\tprintk(\"psa_crypto_init failed: %d\\n\", status);\n\t\treturn -1;\n\t}",
            "\tpsa_crypto_init();",
            1,
        ),
        "must_fail": ["init_result_checked"],
    },
]
