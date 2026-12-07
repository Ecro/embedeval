"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "salt_and_secret_swapped",
        "description": "salt fed as the secret and the secret as the salt",
        "mutation": lambda code: code.replace(
            "PSA_KEY_DERIVATION_INPUT_SALT,\n\t\t\t\t\t\tsalt_in, salt_len",
            "PSA_KEY_DERIVATION_INPUT_SALT,\n\t\t\t\t\t\tikm, ikm_len",
        ).replace(
            "PSA_KEY_DERIVATION_INPUT_SECRET,\n\t\t\t\t\t\tikm, ikm_len",
            "PSA_KEY_DERIVATION_INPUT_SECRET,\n\t\t\t\t\t\tsalt_in, salt_len",
        ),
    },
    {
        "name": "info_dropped",
        "description": "info passed with length 0",
        "mutation": lambda code: code.replace(
            "\t\t\t\t\t\tinfo_in, info_len);", "\t\t\t\t\t\tinfo_in, 0);"
        ),
    },
    {
        "name": "hkdf_sha512",
        "description": "HKDF with SHA-512 instead of SHA-256",
        "mutation": lambda code: code.replace(
            "PSA_ALG_HKDF(PSA_ALG_SHA_256)", "PSA_ALG_HKDF(PSA_ALG_SHA_512)"
        ),
    },
    {
        "name": "fixed_output_length",
        "description": "always derives 32 bytes, ignoring okm_len",
        "mutation": lambda code: code.replace(
            "psa_key_derivation_output_bytes(&op, okm, okm_len);",
            "psa_key_derivation_output_bytes(&op, okm, 32);",
        ),
    },
]
