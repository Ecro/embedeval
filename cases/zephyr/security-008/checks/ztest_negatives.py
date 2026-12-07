"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "plain_hash_not_hmac",
        "description": "SHA-256 of the message, ignoring the key",
        "mutation": lambda code: code.replace(
            "\tpsa_set_key_type(&attrs, PSA_KEY_TYPE_HMAC);",
            "\tsize_t hash_len;\n"
            "\tif (psa_hash_compute(PSA_ALG_SHA_256, msg, msg_len, mac, 32, &hash_len) == PSA_SUCCESS) {\n"
            "\t\treturn 0;\n\t}\n"
            "\tpsa_set_key_type(&attrs, PSA_KEY_TYPE_HMAC);",
        ),
    },
    {
        "name": "key_never_destroyed",
        "description": "the key is not destroyed on success",
        "mutation": lambda code: code.replace(
            "\t\treturn -1;\n\t}\n\n\tpsa_destroy_key(key_id);\n\treturn 0;\n}",
            "\t\treturn -1;\n\t}\n\n\treturn 0;\n}",
        ),
    },
    {
        "name": "key_truncated_to_16_bytes",
        "description": "only the first 16 key bytes are imported",
        "mutation": lambda code: code.replace(
            "\tpsa_set_key_bits(&attrs, PSA_BYTES_TO_BITS(key_len));\n", ""
        ).replace(
            "status = psa_import_key(&attrs, key, key_len, &key_id);",
            "status = psa_import_key(&attrs, key, key_len > 16 ? 16 : key_len, &key_id);",
        ),
    },
    {
        "name": "message_truncated",
        "description": "authenticates only the first 4 bytes of the message",
        "mutation": lambda code: code.replace(
            "status = psa_mac_update(&operation, msg, msg_len);",
            "status = psa_mac_update(&operation, msg, msg_len > 4 ? 4 : msg_len);",
        ),
    },
]
