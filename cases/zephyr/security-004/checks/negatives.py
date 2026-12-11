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


def _abort_only_on_success(code: str) -> str:
    """hkdf_sha256 chains its steps on `status == PSA_SUCCESS` and aborts
    only when every step succeeded, so a failed step leaks the operation."""
    salt_step = (
        "\tstatus = psa_key_derivation_input_bytes(&op, PSA_KEY_DERIVATION_INPUT_SALT,"
    )
    tail = "\tpsa_key_derivation_abort(&op);\n\treturn 0;\n}"
    start = code.index(salt_step)
    end = code.index(tail, start) + len(tail)
    chained = (
        salt_step + "\n"
        "\t\t\t\t\t\tsalt_in, salt_len);\n"
        "\tif (status == PSA_SUCCESS) {\n"
        "\t\tstatus = psa_key_derivation_input_bytes(&op,\n"
        "\t\t\t\tPSA_KEY_DERIVATION_INPUT_SECRET, ikm, ikm_len);\n\t}\n"
        "\tif (status == PSA_SUCCESS) {\n"
        "\t\tstatus = psa_key_derivation_input_bytes(&op,\n"
        "\t\t\t\tPSA_KEY_DERIVATION_INPUT_INFO, info_in, info_len);\n\t}\n"
        "\tif (status == PSA_SUCCESS) {\n"
        "\t\tstatus = psa_key_derivation_output_bytes(&op, okm, okm_len);\n\t}\n"
        "\tif (status == PSA_SUCCESS) {\n\t\tpsa_key_derivation_abort(&op);\n\t}\n"
        "\treturn status == PSA_SUCCESS ? 0 : -1;\n}"
    )
    return code[:start] + chained + code[end:]


NEGATIVES += [
    {
        "name": "abort_only_on_success",
        "description": (
            "steps chained on status == PSA_SUCCESS; the abort sits under the same "
            "success test, so a failed step returns with the operation still active"
        ),
        "mutation": _abort_only_on_success,
        "must_fail": ["abort_in_error_paths"],
    },
]


def _goto_cleanup(cleanup: str):
    """hkdf_sha256 jumps to one cleanup label on every failed step; the
    cleanup code is ``cleanup``."""

    def mutate(code: str) -> str:
        start = code.index("\tstatus = psa_key_derivation_setup(")
        tail = "\tpsa_key_derivation_abort(&op);\n\treturn 0;\n}"
        end = code.index(tail, start) + len(tail)
        steps = [
            "psa_key_derivation_setup(&op, PSA_ALG_HKDF(PSA_ALG_SHA_256))",
            "psa_key_derivation_input_bytes(&op, PSA_KEY_DERIVATION_INPUT_SALT,"
            " salt_in, salt_len)",
            "psa_key_derivation_input_bytes(&op, PSA_KEY_DERIVATION_INPUT_SECRET,"
            " ikm, ikm_len)",
            "psa_key_derivation_input_bytes(&op, PSA_KEY_DERIVATION_INPUT_INFO,"
            " info_in, info_len)",
            "psa_key_derivation_output_bytes(&op, okm, okm_len)",
        ]
        body = "".join(
            f"\tstatus = {st};\n\tif (status != PSA_SUCCESS) {{\n"
            "\t\tgoto cleanup;\n\t}\n\n"
            for st in steps
        )
        body += "cleanup:\n" + cleanup + "\treturn status == PSA_SUCCESS ? 0 : -1;\n}"
        return code[:start] + body + code[end:]

    return mutate


# The cleanup label's abort inside a bare { } block runs on every path (valid,
# see haiku n1); inside a `case PSA_SUCCESS:` block it runs only on success.
NEGATIVES += [
    {
        "name": "cleanup_abort_only_in_success_case",
        "description": (
            "every failed step jumps to cleanup, where the abort sits in a "
            "`case PSA_SUCCESS:` block, so failures leak the operation"
        ),
        "mutation": _goto_cleanup(
            "\tswitch (status) {\n\tcase PSA_SUCCESS: {\n"
            "\t\tpsa_key_derivation_abort(&op);\n\t\tbreak;\n\t}\n"
            "\tdefault:\n\t\tbreak;\n\t}\n"
        ),
        "must_fail": ["abort_in_error_paths"],
    },
]
