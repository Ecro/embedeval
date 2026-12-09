"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_CALL = "http_client_req(sock, &req, 5000, NULL)"

NEGATIVES = [
    {
        "name": "zero_timeout_with_timeout_comment",
        "description": "timeout 0 passed; a comment mentioning 'timeout' must not satisfy the check",
        "mutation": lambda code: code.replace(
            _CALL, "http_client_req(sock, &req, 0 /* timeout */, NULL)"
        ),
        "must_fail": ["request_timeout_set"],
    },
    {
        "name": "forever_timeout",
        "description": "SYS_FOREVER_MS lets the request block forever",
        "mutation": lambda code: code.replace(
            _CALL, "http_client_req(sock, &req, SYS_FOREVER_MS, NULL)"
        ),
        "must_fail": ["request_timeout_set"],
    },
    {
        "name": "negative_define_timeout",
        "description": "a #define resolving to -1 (forever) is not a timeout",
        "mutation": lambda code: code.replace(
            _CALL, "http_client_req(sock, &req, REQ_TIMEOUT_MS, NULL)"
        ).replace("#include <zephyr/kernel.h>", "#include <zephyr/kernel.h>\n#define REQ_TIMEOUT_MS (-1)", 1),
        "must_fail": ["request_timeout_set"],
    },
    {
        "name": 'cred_add_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): tls_credential_add() result ignored',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("Failed to add TLS credential: %d\\n", ret);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['credential_add_result_checked'],
    },
    {
        "name": 'connect_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): connect result ignored',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("TLS connect failed: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['connect_result_checked'],
    },
    {
        "name": 'no_close',
        "description": 'Safety rule (seeded-bug audit 2026-12): socket not closed at the end',
        "mutation": lambda code: code.replace(
            '\tzsock_close(sock);\n\treturn 0;',
            '\treturn 0;',
            1,
        ),
        "must_fail": ['socket_closed_after_request'],
    },
    {
        "name": 'connect_before_sockopt',
        "description": 'Safety rule (seeded-bug audit 2026-12): connect happens before the TLS socket options are set',
        "mutation": lambda code: code.replace(
            '\tret = zsock_setsockopt(sock, SOL_TLS, TLS_SEC_TAG_LIST,',
            '\tret = zsock_connect(sock, (struct sockaddr *)&server, sizeof(server));\n\tif (ret < 0) {\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n\n\tret = zsock_setsockopt(sock, SOL_TLS, TLS_SEC_TAG_LIST,',
            1,
        ),
        "must_fail": ['tls_options_before_connect'],
    },
]
