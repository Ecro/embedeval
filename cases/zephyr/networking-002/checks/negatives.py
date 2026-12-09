"""Seeded violations of the prompt's safety rules.

Each mutation of reference/main.c must fail the named check(s) in
checks/behavior.py.
"""

NEGATIVES = [
    {
        "name": 'socket_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): socket result not checked',
        "mutation": lambda code: code.replace(
            '\tif (sock < 0) {\n\t\tprintk("Failed to create socket: %d\\n", sock);\n\t\treturn sock;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['socket_result_checked'],
    },
    {
        "name": 'sendto_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): sendto error ignored',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("Failed to send: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['sendto_result_checked'],
    },
    {
        "name": 'recvfrom_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): recvfrom error ignored; rx_buf[-1] written',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("Failed to receive: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['recvfrom_result_checked'],
    },
    {
        "name": 'no_close_on_recv_error',
        "description": 'Safety rule (seeded-bug audit 2026-12): socket leaked on the receive error path',
        "mutation": lambda code: code.replace(
            'printk("Failed to receive: %d\\n", ret);\n\t\tzsock_close(sock);',
            'printk("Failed to receive: %d\\n", ret);',
            1,
        ),
        "must_fail": ['socket_closed_on_error_paths'],
    },
    {
        "name": 'no_final_close',
        "description": 'Safety rule (seeded-bug audit 2026-12): socket never closed on the success path',
        "mutation": lambda code: code.replace(
            '\tzsock_close(sock);\n\treturn 0;',
            '\treturn 0;',
            1,
        ),
        "must_fail": ['socket_closed_after_use'],
    },
    {
        "name": 'return_zero_on_error',
        "description": 'Safety rule (seeded-bug audit 2026-12): send failure returns 0',
        "mutation": lambda code: code.replace(
            'printk("Failed to send: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn ret;',
            'printk("Failed to send: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn 0;',
            1,
        ),
        "must_fail": ['error_paths_return_nonzero'],
    },
]
