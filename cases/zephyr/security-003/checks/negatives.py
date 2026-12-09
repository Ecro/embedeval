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
        "name": "counts_zero_bytes",
        "description": "counts zero bytes but still prints RNG OK when the count is above zero",
        "mutation": lambda code: code.replace("if (buf[i] != 0) {", "if (buf[i] == 0) {"),
        "must_fail": ["rng_verdict_follows_nonzero_count"],
    },
    {
        "name": "ok_always",
        "description": "RNG OK on an always-true condition (count >= 0)",
        "mutation": lambda code: code.replace(
            "if (nonzero_count > 0) {", "if (nonzero_count >= 0) {"
        ),
        "must_fail": ["rng_verdict_follows_nonzero_count"],
    },
    {
        "name": "partial_fill",
        "description": "main() fills only half of the 32-byte buffer",
        "mutation": lambda code: code.replace(
            "if (fill_random(buf, sizeof(buf)) != 0) {", "if (fill_random(buf, sizeof(buf) / 2) != 0) {", 1
        ),
        "must_fail": ["main_fills_whole_buffer"],
    },
]
