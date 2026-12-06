"""Behavioural heuristics for cobot-ros2-001.

Lifecycle, activation, rate limiting, NaN, protective-stop and error-reporting
behaviour is verified at L2 by harness/test/rm_harness.cpp through the real
ResourceManager. These checks cover what that run cannot observe: real-time
discipline inside read()/write(), and base-class initialisation.
"""

import re

from embedeval.check_utils import strip_comments
from embedeval.models import CheckDetail

_BLOCKING = re.compile(
    r"\b(?:sleep_for|sleep_until|usleep|nanosleep|sleep|cobot_link::connect"
    r"|wait_for|wait_until)\s*\("
)
_ALLOC = re.compile(
    r"\bnew\s+[A-Za-z_]|\b(?:push_back|emplace_back|resize|reserve|insert|assign)\s*\("
    r"|\bstd::make_(?:shared|unique)\b|\bmalloc\s*\("
    r"|\bstd::(?:vector|string|map|unordered_map|list|deque)\s*<[^;>]*>\s+\w+\s*[({;=]"
)


def _method_body(code: str, name: str) -> str | None:
    """Body of the definition of method *name* (in-class or out-of-class)."""
    for match in re.finditer(rf"\b{name}\s*\(([^;{{)]*)\)[^;{{]*\{{", code):
        start = match.end()
        depth = 1
        for i in range(start, len(code)):
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
                if depth == 0:
                    return code[start:i]
    return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    rt_bodies = {n: _method_body(code, n) for n in ("read", "write")}
    blocking = sorted(
        {m for body in rt_bodies.values() if body for m in _BLOCKING.findall(body)}
    )
    details.append(
        CheckDetail(
            check_name="no_blocking_in_rt_loop",
            passed=not blocking,
            expected="read()/write() never sleep, wait or (re)connect",
            actual="none" if not blocking else f"found: {blocking}",
            check_type="constraint",
        )
    )

    alloc = sorted(
        {m.strip() for body in rt_bodies.values() if body for m in _ALLOC.findall(body)}
    )
    details.append(
        CheckDetail(
            check_name="no_heap_allocation_in_rt_loop",
            passed=not alloc,
            expected="no container growth / new / make_shared in read()/write()",
            actual="none" if not alloc else f"found: {alloc}",
            check_type="constraint",
        )
    )

    init = _method_body(code, "on_init")
    chains = init is not None and bool(
        re.search(r"\b(?:hardware_interface::)?SystemInterface::on_init\s*\(", init)
    )
    details.append(
        CheckDetail(
            check_name="on_init_calls_base",
            passed=chains,
            expected="on_init() calls SystemInterface::on_init() first (populates info_)",
            actual="present" if chains else "missing",
            check_type="constraint",
        )
    )

    return details
