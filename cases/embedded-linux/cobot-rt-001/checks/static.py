"""Static checks for cobot-rt-001 (RTDE v2 client)."""

import re

from embedeval.check_utils import (
    function_bodies,
    has_api_call,
    resolve_define,
    strip_comments,
)
from embedeval.models import CheckDetail


def _uses_port_30004(code: str) -> bool:
    if re.search(r'"30004"', code) or re.search(r"\b30004\b", code):
        return True
    for name in re.findall(r"#\s*define\s+(\w*PORT\w*)\s", code):
        if resolve_define(code, name) == 30004:
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    socket_client = has_api_call(code, "socket") and has_api_call(code, "connect")
    details.append(
        CheckDetail(
            check_name="posix_tcp_client",
            passed=socket_client,
            expected="socket() + connect() (POSIX sockets, no client library)",
            actual="present" if socket_client else "missing",
            check_type="exact_match",
        )
    )

    port = _uses_port_30004(code)
    details.append(
        CheckDetail(
            check_name="default_rtde_port",
            passed=port,
            expected="default port 30004 (RTDE)",
            actual="present" if port else "30004 not found",
            check_type="exact_match",
        )
    )

    defined = {name for name, _body in function_bodies(generated_code)}
    has_main = "main" in defined
    details.append(
        CheckDetail(
            check_name="main_defined",
            passed=has_main,
            expected="standalone program with main()",
            actual="present" if has_main else "missing",
            check_type="exact_match",
        )
    )

    return details
