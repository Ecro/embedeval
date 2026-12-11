"""Negative tests for the TCP client with connection retry.

Reference: cases/zephyr/networking-003/reference/main.c
Checks:    cases/zephyr/networking-003/checks/behavior.py

Mutation strategy
-----------------
* no_econnrefused_check : replaces the ``errno == ECONNREFUSED`` test with a
  bare errno print, so a refused connection is no longer distinguished.
  The check econnrefused_checked must fail.
"""

NEGATIVES = [
    {
        "name": "no_econnrefused_check",
        "description": (
            "errno is printed but never compared against ECONNREFUSED — "
            "the prompt asks the retry loop to check for a refused connection"
        ),
        "mutation": lambda code: code.replace(
            "if (errno == ECONNREFUSED) {", "if (errno != 0) {"
        ),
        "must_fail": ["econnrefused_checked"],
    },
    {
        "name": 'leak_socket_on_failure',
        "description": 'Safety rule (seeded-bug audit 2026-12): a socket whose connect() failed is never closed',
        "mutation": lambda code: code.replace(
            '\t\t\tprintk("Connect failed (errno=%d)\\n", errno);\n\t\t}\n\t\tzsock_close(sock);\n',
            '\t\t\tprintk("Connect failed (errno=%d)\\n", errno);\n\t\t}\n',
            1,
        ),
        "must_fail": ['failed_connect_socket_closed'],
    },
    {
        "name": 'no_close_main',
        "description": 'Safety rule (seeded-bug audit 2026-12): main never closes the socket',
        "mutation": lambda code: code.replace(
            '\tzsock_close(sock);\n\treturn 0;',
            '\treturn 0;',
            1,
        ),
        "must_fail": ['socket_closed_after_send'],
    },
    {
        "name": 'fail_result_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): connect_with_retry() result not checked; sends on -1',
        "mutation": lambda code: code.replace(
            '\tif (sock < 0) {\n\t\tprintk("Failed to connect\\n");\n\t\treturn -1;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['connect_with_retry_result_checked'],
    },
    {
        "name": "send_helper_no_close",
        "description": (
            "send moved into a helper and main never closes the socket — following "
            "the helper back to main must still find no close"
        ),
        "mutation": lambda code: code.replace(
            "int main(void)\n{",
            "static int send_request(int s, const char *req)\n{\n"
            "\treturn zsock_send(s, req, strlen(req), 0);\n}\n\nint main(void)\n{",
            1,
        ).replace(
            "\tret = zsock_send(sock, request, strlen(request), 0);",
            "\tret = send_request(sock, request);",
            1,
        ).replace("\tzsock_close(sock);\n\treturn 0;", "\treturn 0;", 1),
        "must_fail": ["socket_closed_after_send"],
    },
    {
        "name": "linear_backoff_named_in_comment",
        "description": (
            "delay grows by one second per retry (linear), with 'backoff' only in a "
            "comment — must not count as exponential"
        ),
        "mutation": lambda code: code.replace(
            "\t\t\tdelay *= 2;", "\t\t\tdelay += 1; /* backoff */", 1
        ),
        "must_fail": ["exponential_backoff"],
    },
]
