"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "hallucinated_digest",
        "description": "expected_hash constant is wrong in one byte",
        "mutation": lambda code: code.replace(
            "\t0x85, 0xb5, 0x4e, 0xe9, 0x7b, 0x8d, 0x5f, 0xe6,",
            "\t0x85, 0xb5, 0x4e, 0xe9, 0x7b, 0x8d, 0x5f, 0xe7,",
        ),
    },
    {
        "name": "sha224_instead",
        "description": "PSA_ALG_SHA_224 computed into the 32-byte buffer",
        "mutation": lambda code: code.replace(
            "psa_hash_compute(PSA_ALG_SHA_256,", "psa_hash_compute(PSA_ALG_SHA_224,"
        ).replace("if (hash_len != SHA256_DIGEST_SIZE) {", "if (hash_len == 0) {"),
    },
    {
        "name": "length_ignored",
        "description": "always hashes 16 bytes regardless of len",
        "mutation": lambda code: code.replace(
            "psa_hash_compute(PSA_ALG_SHA_256, data, len, digest,",
            "psa_hash_compute(PSA_ALG_SHA_256, data, 16, digest,",
        ),
    },
    {
        "name": "hashes_into_scratch",
        "description": "computes into a local buffer and never copies it to digest",
        "mutation": lambda code: code.replace(
            "\tsize_t hash_len = 0;\n\tpsa_status_t status = psa_hash_compute(PSA_ALG_SHA_256, data, len, digest,",
            "\tsize_t hash_len = 0;\n\tuint8_t scratch[SHA256_DIGEST_SIZE];\n"
            "\tpsa_status_t status = psa_hash_compute(PSA_ALG_SHA_256, data, len, scratch,",
        ),
    },
]
