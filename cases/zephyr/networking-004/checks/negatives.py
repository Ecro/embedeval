"""Negative tests for the CoAP GET client.

Reference: cases/zephyr/networking-004/reference/main.c
Checks:    cases/zephyr/networking-004/checks/behavior.py

Mutation strategy
-----------------
* whole_path_single_option : replaces the per-segment loop with one
  coap_packet_append_option(..., RESOURCE_PATH, strlen(RESOURCE_PATH)) call,
  so the server is asked for a single segment named "sensors/temp".
  The check uri_path_one_option_per_segment must fail.
"""

import re


def _single_option(code: str) -> str:
    return re.sub(
        r"\tconst char \*seg = RESOURCE_PATH;\n\n\twhile \(\*seg != '\\0'\) \{.*?\n\t\}\n",
        "\tret = coap_packet_append_option(&request, COAP_OPTION_URI_PATH,\n"
        "\t\t\t\t\tRESOURCE_PATH, strlen(RESOURCE_PATH));\n"
        "\tif (ret < 0) {\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n",
        code,
        count=1,
        flags=re.DOTALL,
    )


NEGATIVES = [
    {
        "name": "whole_path_single_option",
        "description": (
            "\"sensors/temp\" appended as one Uri-Path option — CoAP needs one "
            "option per path segment, so the server sees a different resource"
        ),
        "mutation": _single_option,
        "must_fail": ["uri_path_one_option_per_segment"],
    },
    {
        "name": 'parse_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): coap_packet_parse result ignored',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("Failed to parse CoAP response: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['parse_result_checked'],
    },
    {
        "name": 'recv_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): recvfrom result unchecked; a negative length is parsed',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("Failed to receive response: %d\\n", ret);\n\t\tzsock_close(sock);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['recvfrom_result_checked'],
    },
    {
        "name": 'no_close',
        "description": 'Safety rule (seeded-bug audit 2026-12): socket never closed on the success path',
        "mutation": lambda code: code.replace(
            '\tzsock_close(sock);\n\treturn 0;',
            '\treturn 0;',
            1,
        ),
        "must_fail": ['socket_closed_after_use'],
    },
    {
        "name": 'leak_on_parse_error',
        "description": 'Safety rule (seeded-bug audit 2026-12): socket leaked on parse error',
        "mutation": lambda code: code.replace(
            'printk("Failed to parse CoAP response: %d\\n", ret);\n\t\tzsock_close(sock);',
            'printk("Failed to parse CoAP response: %d\\n", ret);',
            1,
        ),
        "must_fail": ['socket_closed_on_error_paths'],
    },
]
