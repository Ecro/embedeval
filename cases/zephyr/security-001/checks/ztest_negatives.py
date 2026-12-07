"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "key_leaked_on_error",
        "description": "the key is destroyed only when encryption succeeds",
        "mutation": lambda code: code.replace(
            "\t\t\t\t    out, out_size, out_len);\n\tpsa_destroy_key(key_id);\n"
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"Encryption failed: %d\\n\", status);\n"
            "\t\treturn -1;\n\t}",
            "\t\t\t\t    out, out_size, out_len);\n"
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"Encryption failed: %d\\n\", status);\n"
            "\t\treturn -1;\n\t}\n\tpsa_destroy_key(key_id);",
        ),
    },
    {
        "name": "key_never_destroyed",
        "description": "decrypt never destroys its key",
        "mutation": lambda code: code.replace(
            "\t\t\t\t    out, out_size, out_len);\n\tpsa_destroy_key(key_id);\n"
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"Decryption failed",
            "\t\t\t\t    out, out_size, out_len);\n"
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"Decryption failed",
        ),
    },
    {
        "name": "aes_128_key",
        "description": "imports only the first 16 key bytes as AES-128",
        "mutation": lambda code: code.replace(
            "psa_set_key_bits(&attributes, 256);", "psa_set_key_bits(&attributes, 128);"
        ).replace(
            "return psa_import_key(&attributes, key, AES_KEY_SIZE, key_id);",
            "return psa_import_key(&attributes, key, 16, key_id);",
        ),
    },
    {
        "name": "ecb_mode",
        "description": "ECB instead of CBC (and no IV)",
        "mutation": lambda code: code.replace("PSA_ALG_CBC_NO_PADDING", "PSA_ALG_ECB_NO_PADDING"),
    },
    {
        "name": "partial_block_accepted",
        "description": "no length validation: a partial block is padded silently",
        "mutation": lambda code: code.replace(
            "\tif (in_len == 0 || (in_len % AES_BLOCK_SIZE) != 0) {\n\t\treturn -1;\n\t}\n",
            "\tuint8_t padded[64] = {0};\n\tif (in_len % AES_BLOCK_SIZE) {\n"
            "\t\tmemcpy(padded, in, in_len);\n\t\tin = padded;\n"
            "\t\tin_len = (in_len + 15) / 16 * 16;\n\t}\n",
        ),
    },
]
