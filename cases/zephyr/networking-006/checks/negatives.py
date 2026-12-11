"""Seeded violations of the prompt's safety rules.

Each mutation of reference/main.c must fail the named check(s) in
checks/behavior.py.
"""

NEGATIVES = [
    {
        "name": 'no_error_check',
        "description": 'Safety rule (seeded-bug audit 2026-12): recv < 0 not handled; recv_buf[-1] written',
        "mutation": lambda code: code.replace(
            '\t\tif (ret < 0) {\n\t\t\tprintk("Receive error: %d\\n", ret);\n\t\t\tbreak;\n\t\t}\n',
            '',
            1,
        ),
        "must_fail": ['recv_error_checked'],
    },
    {
        "name": 'no_client_close',
        "description": 'Safety rule (seeded-bug audit 2026-12): client socket leaked',
        "mutation": lambda code: code.replace(
            '\tzsock_close(client_sock);\n\tzsock_close(serv_sock);',
            '\tzsock_close(serv_sock);',
            1,
        ),
        "must_fail": ['client_socket_closed'],
    },
    {
        "name": 'no_server_close',
        "description": 'Safety rule (seeded-bug audit 2026-12): server socket leaked',
        "mutation": lambda code: code.replace(
            '\tzsock_close(client_sock);\n\tzsock_close(serv_sock);',
            '\tzsock_close(client_sock);',
            1,
        ),
        "must_fail": ['server_socket_closed'],
    },
    {
        "name": 'bind_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): bind error ignored',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("Failed to bind socket: %d\\n", ret);\n\t\tzsock_close(serv_sock);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['bind_result_checked'],
    },
    {
        "name": 'accept_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): accept error ignored',
        "mutation": lambda code: code.replace(
            '\tif (client_sock < 0) {\n\t\tprintk("Failed to accept: %d\\n", client_sock);\n\t\tzsock_close(serv_sock);\n\t\treturn client_sock;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['accept_result_checked'],
    },
    {
        "name": "closed_check_on_other_result",
        "description": "the recv() == 0 branch is gone; the only == 0 test is on "
        "zsock_listen()'s result in the same variable, before recv runs",
        "mutation": lambda code: code.replace(
            '\t\tif (ret == 0) {\n\t\t\tprintk("Connection closed by client\\n");\n\t\t\tbreak;\n\t\t}\n',
            "",
            1,
        ).replace(
            "\tret = zsock_listen(serv_sock, 1);\n",
            "\tret = zsock_listen(serv_sock, 1);\n\tif (ret == 0) {\n\t\tprintk(\"Listening\\n\");\n\t}\n",
            1,
        ),
        "must_fail": ["connection_closed_check"],
    },
]
