"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "strlen_lengths",
        "description": "PEM lengths without the terminating NUL",
        "mutation": lambda code: code.replace("ca_cert, sizeof(ca_cert)", "ca_cert, strlen(ca_cert)")
        .replace("client_cert, sizeof(client_cert)", "client_cert, strlen(client_cert)")
        .replace("client_key, sizeof(client_key)", "client_key, strlen(client_key)")
        .replace("#include <zephyr/kernel.h>", "#include <zephyr/kernel.h>\n#include <string.h>"),
    },
    {
        "name": "different_tag_for_key",
        "description": "the private key goes under another sec_tag",
        "mutation": lambda code: code.replace(
            "ret = tls_credential_add(TLS_SEC_TAG,\n\t\t\t\t TLS_CREDENTIAL_PRIVATE_KEY,",
            "ret = tls_credential_add(TLS_SEC_TAG + 1,\n\t\t\t\t TLS_CREDENTIAL_PRIVATE_KEY,",
        ),
    },
    {
        "name": "client_cert_as_ca",
        "description": "client certificate registered with the CA type",
        "mutation": lambda code: code.replace(
            "TLS_CREDENTIAL_SERVER_CERTIFICATE,\n\t\t\t\t client_cert",
            "TLS_CREDENTIAL_CA_CERTIFICATE,\n\t\t\t\t client_cert",
        ),
    },
    {
        "name": "ca_and_cert_swapped",
        "description": "CA and client certificate buffers swapped",
        "mutation": lambda code: code.replace(
            "TLS_CREDENTIAL_CA_CERTIFICATE,\n\t\t\t\t ca_cert, sizeof(ca_cert)",
            "TLS_CREDENTIAL_CA_CERTIFICATE,\n\t\t\t\t client_cert, sizeof(client_cert)",
        ),
    },
    {
        "name": "cert_ret_unchecked",
        "description": "client-certificate add result ignored",
        "mutation": lambda code: code.replace(
            "\tif (ret != 0) {\n\t\tprintk(\"Failed to add client cert: %d\\n\", ret);\n"
            "\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
    },
    {
        "name": "key_failure_returns_0",
        "description": "a failed private-key add is reported as success",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"Failed to add client key: %d\\n\", ret);\n\t\treturn ret;",
            "\t\tprintk(\"Failed to add client key: %d\\n\", ret);\n\t\treturn 0;",
            1,
        ),
    },
]
