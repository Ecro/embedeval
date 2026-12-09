"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "fixed_size_fill",
        "description": "always fills 32 bytes whatever len is",
        "mutation": lambda code: code.replace(
            "psa_status_t status = psa_generate_random(buf, len);",
            "psa_status_t status = psa_generate_random(buf, 32);",
        ),
    },
    {
        "name": "counter_not_random",
        "description": "fills with a counter pattern instead of the RNG",
        "mutation": lambda code: code.replace(
            "\tpsa_status_t status = psa_generate_random(buf, len);",
            "\tstatic uint8_t n;\n\tfor (size_t i = 0; i < len; i++) {\n\t\tbuf[i] = n++;\n\t}\n"
            "\tpsa_status_t status = PSA_SUCCESS;",
        ),
    },
    {
        "name": "same_bytes_every_call",
        "description": "generates once and returns the same bytes on every call",
        "mutation": lambda code: code.replace(
            "\tpsa_status_t status = psa_generate_random(buf, len);",
            "\tstatic uint8_t pool[1024];\n\tstatic bool ready;\n\tpsa_status_t status = PSA_SUCCESS;\n"
            "\tif (!ready) {\n\t\tstatus = psa_generate_random(pool, sizeof(pool));\n\t\tready = true;\n\t}\n"
            "\tmemcpy(buf, pool, len);",
        ),
    },
    {
        "name": "half_filled",
        "description": "fills only the first half of the buffer",
        "mutation": lambda code: code.replace(
            "psa_status_t status = psa_generate_random(buf, len);",
            "psa_status_t status = psa_generate_random(buf, len / 2);",
        ),
    },
    {
        "name": "rng_failure_ignored",
        "description": "fill_random() returns 0 even when psa_generate_random() fails",
        "mutation": lambda code: code.replace(
            "\tif (status != PSA_SUCCESS) {\n\t\tprintk(\"psa_generate_random failed: %d\\n\", status);\n"
            "\t\treturn -1;\n\t}\n\treturn 0;",
            "\t(void)status;\n\treturn 0;",
        ),
    },
]
