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
]
