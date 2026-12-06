"""Seeded bugs for cobot-rt-001 checks (reference: reference/main.c).

Protocol bugs are caught at L2 by harness/mock_rtde.py. Runtime mutants
verified to fail L2 when the case was authored (2026-12-06):
  - one recv() per read (no short-read loop) -> stream desync, pause never
    confirmed (mock: "did not close the connection after the pause")
  - doubles decoded without be64toh          -> wrong "last actual_q" line
  - no pause handshake before close          -> mock exit 1
  - v1-style output setup (no frequency)     -> recipe rejected by mock
"""

NEGATIVES = [
    {
        "name": "no_socket_client",
        "description": "Uses a (non-existent) UR client library instead of sockets",
        "mutation": lambda code: code.replace(
            "fd = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);",
            "fd = ur_rtde_open(ai);",
        ).replace(
            "if (connect(fd, ai->ai_addr, ai->ai_addrlen) == 0) {",
            "if (fd >= 0) {",
        ),
        "must_fail": ["posix_tcp_client"],
    },
    {
        "name": "wrong_default_port",
        "description": "Default port set to the primary interface (30001)",
        "mutation": lambda code: code.replace(
            '#define RTDE_PORT_DEFAULT          "30004"',
            '#define RTDE_PORT_DEFAULT          "30001"',
        ),
        "must_fail": ["default_rtde_port"],
    },
    {
        "name": "no_main",
        "description": "Written as a library function instead of a program",
        "mutation": lambda code: code.replace(
            "int main(int argc, char **argv)",
            "int rtde_monitor_run(int argc, char **argv)",
        ),
        "must_fail": ["main_defined"],
    },
    {
        "name": "sigpipe_kills_process",
        "description": "send() without MSG_NOSIGNAL and SIGPIPE not ignored",
        "mutation": lambda code: code.replace(
            "send(fd, buf + sent, len - sent, MSG_NOSIGNAL)",
            "send(fd, buf + sent, len - sent, 0)",
        ),
        "must_fail": ["sigpipe_handled"],
    },
    {
        "name": "socket_never_closed",
        "description": "Connection left open on every exit path",
        "mutation": lambda code: (
            code.replace("\tclose(fd);\n", "")
            .replace("\t\tclose(fd);\n", "")
            .replace("\t\t\tclose(fd);\n", "")
            .replace("\t\tclose(fd);\n", "")
        ),
        "must_fail": ["socket_closed"],
    },
    {
        "name": "always_exit_zero",
        "description": "Errors reported on stderr but the program still exits 0",
        "mutation": lambda code: code.replace("EXIT_FAILURE", "EXIT_SUCCESS"),
        "must_fail": ["nonzero_exit_on_error"],
    },
]
