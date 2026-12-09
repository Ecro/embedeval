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
        "name": "hash_status_ignored",
        "description": "sha256_compute() ignores the psa_hash_compute() status",
        "mutation": lambda code: code.replace(
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"SHA-256 compute failed: %d\\n\", status);\n"
            "\t\treturn -1;\n\t}\n\tif (hash_len",
            "\t(void)status;\n\tif (hash_len",
        ),
        "must_fail": ["hash_compute_status_checked"],
    },
    {
        "name": "verdict_inverted",
        "description": "prints SHA-256 OK when the digests differ",
        "mutation": lambda code: code.replace(
            "if (memcmp(hash, expected_hash, SHA256_DIGEST_SIZE) == 0) {",
            "if (memcmp(hash, expected_hash, SHA256_DIGEST_SIZE) != 0) {",
        ),
        "must_fail": ["verdict_matches_comparison"],
    },
    {
        "name": "half_digest_compared",
        "description": "only the first 16 digest bytes are compared",
        "mutation": lambda code: code.replace(
            "if (memcmp(hash, expected_hash, SHA256_DIGEST_SIZE) == 0) {",
            "if (memcmp(hash, expected_hash, 16) == 0) {",
        ),
        "must_fail": ["digest_compared_in_full"],
    },
]
