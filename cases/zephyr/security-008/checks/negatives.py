"""Negative tests for security-008 (HMAC-SHA256 message authentication)."""


def _goto_cleanup_without_abort(code: str) -> str:
    """Single-exit form whose cleanup label destroys the key but never aborts."""
    for api in ("psa_mac_update", "psa_mac_sign_finish"):
        code = code.replace(
            f'\t\tprintk("{api} failed: %d\\n", status);\n'
            "\t\tpsa_mac_abort(&operation);\n"
            "\t\tpsa_destroy_key(key_id);\n"
            "\t\treturn -1;\n",
            "\t\tgoto cleanup;\n",
            1,
        )
    return code.replace(
        "\tpsa_destroy_key(key_id);\n\treturn 0;\n}",
        "\tpsa_destroy_key(key_id);\n\treturn 0;\n\n"
        "cleanup:\n\tpsa_destroy_key(key_id);\n\treturn -1;\n}",
        1,
    )


NEGATIVES = [
    {
        "name": "no_abort_on_error",
        "mutation": lambda code: code.replace("\t\tpsa_mac_abort(&operation);\n", ""),
        "must_fail": ["mac_abort_in_error_paths"],
    },
    {
        "name": "key_leaked_on_error",
        "mutation": lambda code: code.replace("\t\tpsa_destroy_key(key_id);\n", ""),
        "must_fail": ["error_path_key_destroyed"],
    },
    {
        # The goto idiom is accepted only when the label itself cleans up.
        "name": "goto_cleanup_without_abort",
        "mutation": _goto_cleanup_without_abort,
        "must_fail": ["mac_abort_in_error_paths"],
    },
    {
        "name": "init_unchecked",
        "description": "psa_crypto_init() status ignored",
        "mutation": lambda code: code.replace(
            "\tstatus = psa_crypto_init();\n\tif (status != PSA_SUCCESS) {\n"
            "\t\tprintk(\"psa_crypto_init failed: %d\\n\", status);\n"
            "\t\tprintk(\"HMAC FAILED\\n\");\n\t\treturn -1;\n\t}",
            "\tstatus = psa_crypto_init();\n\t(void)status;",
            1,
        ),
        "must_fail": ["psa_results_checked"],
    },
    {
        "name": "update_unchecked",
        "description": "psa_mac_update() failure ignored; finish runs on a failed operation",
        "mutation": lambda code: code.replace(
            "\tstatus = psa_mac_update(&operation, msg, msg_len);\n\tif (status != PSA_SUCCESS) {\n"
            "\t\tprintk(\"psa_mac_update failed: %d\\n\", status);\n\t\tpsa_mac_abort(&operation);\n"
            "\t\tpsa_destroy_key(key_id);\n\t\treturn -1;\n\t}",
            "\t(void)psa_mac_update(&operation, msg, msg_len);",
            1,
        ),
        "must_fail": ["psa_results_checked"],
    },
    {
        "name": "no_abort_on_update_error",
        "description": "the update error path destroys the key but never aborts the operation",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"psa_mac_update failed: %d\\n\", status);\n\t\tpsa_mac_abort(&operation);\n",
            "\t\tprintk(\"psa_mac_update failed: %d\\n\", status);\n",
            1,
        ),
        "must_fail": ["mac_abort_in_error_paths"],
    },
    {
        "name": "no_destroy_on_setup_error",
        "description": "the setup error path returns without destroying the key",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"psa_mac_sign_setup failed: %d\\n\", status);\n"
            "\t\tpsa_mac_abort(&operation);\n\t\tpsa_destroy_key(key_id);\n",
            "\t\tprintk(\"psa_mac_sign_setup failed: %d\\n\", status);\n"
            "\t\tpsa_mac_abort(&operation);\n",
            1,
        ),
        "must_fail": ["error_path_key_destroyed"],
    },
]
