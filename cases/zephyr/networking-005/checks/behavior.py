"""Behavioral checks for HTTP client with TLS."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import strip_comments

import re

# Kernel time constants a millisecond timeout is commonly built from.
_TIME_CONSTANTS = {"MSEC_PER_SEC": 1000, "USEC_PER_MSEC": 1000}
_FOREVER = ("SYS_FOREVER_MS", "K_FOREVER")


def _call_args(code: str, api: str) -> list[list[str]]:
    """Top-level argument lists of every ``api(...)`` call in ``code``."""
    calls = []
    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", code):
        depth, args, cur = 1, [], ""
        for ch in code[m.end():]:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    break
            if ch == "," and depth == 1:
                args.append(cur.strip())
                cur = ""
            else:
                cur += ch
        calls.append(args)
    return calls


def _eval_ms(code: str, expr: str, depth: int = 4) -> int | None:
    """Integer value of a timeout expression, resolving #defines and
    ``const`` integer variables; None if it cannot be resolved."""
    def ident(m: "re.Match[str]") -> str:
        name = m.group(0)
        if name in _TIME_CONSTANTS:
            return str(_TIME_CONSTANTS[name])
        d = re.search(rf"#define\s+{name}\s+([^\n]+)", code) or re.search(
            rf"\b(?:const\s+)?(?:u?int\d*_t|int|long|unsigned)\s+{name}\s*=\s*([^;]+);", code
        )
        if d and depth > 0:
            v = _eval_ms(code, d.group(1), depth - 1)
            if v is not None:
                return f"({v})"
        return name

    expr = re.sub(r"\b[A-Za-z_]\w*\b", ident, expr)
    expr = re.sub(r"(?<=\d)[uUlL]+\b", "", expr)
    if not re.fullmatch(r"[\d\s+\-*/()]+", expr) or "**" in expr:
        return None
    try:
        return int(eval(expr, {"__builtins__": {}}))  # digits/operators only
    except Exception:
        return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate HTTPS client behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: TLS credential registered BEFORE socket connect
    cred_pos = find_in_code(generated_code, "tls_credential_add")
    connect_pos = find_in_code(generated_code, "zsock_connect")
    cred_before_connect = (
        cred_pos != -1 and connect_pos != -1 and cred_pos < connect_pos
    )
    details.append(
        CheckDetail(
            check_name="credential_before_connect",
            passed=cred_before_connect,
            expected="tls_credential_add() called before zsock_connect()",
            actual="correct" if cred_before_connect else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: TLS socket (not plain TCP)
    has_tls = (
        scoped_contains(generated_code, 'IPPROTO_TLS_1_2', scope='code_only')
        or scoped_contains(generated_code, 'IPPROTO_TLS_1_3', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="tls_socket_used",
            passed=has_tls,
            expected="TLS socket protocol (IPPROTO_TLS_1_2/1_3) used",
            actual="present" if has_tls else "missing — HTTP without TLS",
            check_type="exact_match",
        )
    )

    # Check 3: Security tag set on socket (links cert to socket)
    has_sec_tag = scoped_contains(generated_code, 'TLS_SEC_TAG_LIST', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sec_tag_set_on_socket",
            passed=has_sec_tag,
            expected="TLS_SEC_TAG_LIST setsockopt applied to socket",
            actual="present" if has_sec_tag else "missing — cert not linked to socket",
            check_type="exact_match",
        )
    )

    # Check 4: Response callback defined and assigned
    has_response_cb = (
        scoped_contains(generated_code, 'response', scope='code_only')
        and (scoped_contains(generated_code, 'HTTP_DATA_FINAL', scope='code_only') or scoped_contains(generated_code, 'data_len', scope='code_only')
             or scoped_contains(generated_code, 'http_status', scope='code_only') or scoped_contains(generated_code, 'response_cb', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="response_callback_defined",
            passed=has_response_cb,
            expected="HTTP response callback defined and assigned",
            actual="present" if has_response_cb else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Timeout specified in http_client_req (not 0, negative or
    # forever). The third argument is a millisecond count in Zephyr 4.1;
    # resolve #defines / const ints / MSEC_PER_SEC (``5 * MSEC_PER_SEC``).
    # An expression that cannot be resolved (runtime variable) is accepted
    # unless it names a forever constant.
    code_nc = strip_comments(generated_code)
    timeout_args = [a[2] for a in _call_args(code_nc, "http_client_req") if len(a) >= 3]
    timeout_vals = [_eval_ms(code_nc, a) for a in timeout_args]
    has_timeout = bool(timeout_args) and all(
        (v is not None and v > 0)
        or (v is None and not any(f in a for f in _FOREVER))
        for a, v in zip(timeout_args, timeout_vals)
    )
    details.append(
        CheckDetail(
            check_name="request_timeout_set",
            passed=has_timeout,
            expected="Non-zero timeout passed to http_client_req()",
            actual=(
                f"timeout args {timeout_args} -> {timeout_vals}"
                if has_timeout
                else f"bad/missing timeout {timeout_args} -> {timeout_vals} — may block forever"
            ),
            check_type="constraint",
        )
    )

    # Check 6: Port 443 used (HTTPS standard port)
    has_port_443 = scoped_contains(generated_code, '443', scope='code_only')
    details.append(
        CheckDetail(
            check_name="https_port_443",
            passed=has_port_443,
            expected="Port 443 used for HTTPS",
            actual="present" if has_port_443 else "missing — wrong port for HTTPS",
            check_type="exact_match",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
