"""Behavioural heuristics for cobot-rt-001.

Protocol correctness (handshake, framing, endianness, pause) is verified at L2
against harness/mock_rtde.py. These checks cover failure-path robustness the
happy-path mock run does not exercise.
"""

import re

from embedeval.check_utils import has_api_call, scoped_contains, strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    # A write to a socket the controller closed raises SIGPIPE, which kills
    # the process with no message — requirement 6.
    sigpipe = bool(
        re.search(r"\bMSG_NOSIGNAL\b", code)
        or re.search(r"\bSO_NOSIGPIPE\b", code)
        or re.search(r"\bsignal\s*\(\s*SIGPIPE\s*,\s*SIG_IGN\s*\)", code)
        or (
            re.search(r"\bsigaction\s*\(\s*SIGPIPE\b", code)
            and scoped_contains(code, "SIG_IGN")
        )
    )
    details.append(
        CheckDetail(
            check_name="sigpipe_handled",
            passed=sigpipe,
            expected="MSG_NOSIGNAL, SO_NOSIGPIPE or SIGPIPE ignored",
            actual="handled" if sigpipe else "SIGPIPE would kill the process",
            check_type="constraint",
        )
    )

    closed = has_api_call(code, "close") or has_api_call(code, "shutdown")
    details.append(
        CheckDetail(
            check_name="socket_closed",
            passed=closed,
            expected="connection closed with close()/shutdown()",
            actual="present" if closed else "missing",
            check_type="constraint",
        )
    )

    failure_status = bool(
        re.search(r"\bEXIT_FAILURE\b", code)
        or re.search(r"\breturn\s+[1-9]\d*\s*;", code)
        or re.search(r"\bexit\s*\(\s*[1-9]\d*\s*\)", code)
    )
    details.append(
        CheckDetail(
            check_name="nonzero_exit_on_error",
            passed=failure_status,
            expected="non-zero exit status on protocol/connection errors",
            actual="present" if failure_status else "no failure exit path",
            check_type="constraint",
        )
    )

    return details
