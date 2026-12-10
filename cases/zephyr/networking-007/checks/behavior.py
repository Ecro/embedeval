"""Behavioral checks for DNS resolution with timeout."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import resolve_define
from embedeval.check_utils import scoped_contains

# ---- shared flow helpers (local copy; keep in sync across cases) ----
def _blank(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)


def _match_close(code: str, pos: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _stmt_span(code: str, start: int) -> tuple[int, int]:
    """Span of the statement starting at ``start`` (a block or up to ';')."""
    m = re.compile(r"\s*").match(code, start)
    s = m.end() if m else start
    if s < len(code) and code[s] == "{":
        return s, _match_close(code, s, "{", "}") + 1
    m = re.match(r"(?:if|while|for)\s*\(", code[s:])
    if m:
        close = _match_close(code, s + m.end() - 1, "(", ")")
        _, end = _stmt_span(code, close + 1)
        e = re.match(r"\s*else\b", code[end:])
        if e:
            _, end = _stmt_span(code, end + e.end())
        return s, end
    semi = code.find(";", s)
    return s, (semi + 1 if semi != -1 else len(code))


def _if_branches(code: str, pred) -> list[tuple[int, int, int]]:
    """(if_start, body_start, body_end) for each ``if (cond)`` whose condition text satisfies pred."""
    out = []
    for m in re.finditer(r"\bif\s*\(", code):
        close = _match_close(code, m.end() - 1, "(", ")")
        if pred(code[m.end():close]):
            b0, b1 = _stmt_span(code, close + 1)
            out.append((m.start(), b0, b1))
    return out


def _leaves(text: str) -> bool:
    return bool(re.search(r"\b(?:return|goto|break)\b", text))


def _result_checked(code: str, api: str, need_exit: bool = True) -> bool:
    """Every call of ``api`` has its result tested by an if that (optionally) leaves the path."""
    b = _blank(code)
    calls = [m for m in re.finditer(rf"\b{api}\s*\(", b)]
    if not calls:
        return True
    for c in calls:
        line_start = b.rfind(";", 0, c.start())
        line_start = max(line_start, b.rfind("{", 0, c.start()), b.rfind("}", 0, c.start()))
        prefix = b[line_start + 1:c.start()]
        ok = False
        if re.search(r"\b(?:if|while)\s*\(", prefix) or re.search(r"\breturn\b", prefix):
            # call inside a condition or returned directly
            if re.search(r"\breturn\b", prefix):
                ok = True
            else:
                m = list(re.finditer(r"\b(?:if|while)\s*\(", prefix))[-1]
                open_p = line_start + 1 + m.end() - 1
                close = _match_close(b, open_p, "(", ")")
                _, end = _stmt_span(b, close + 1)
                ok = (not need_exit) or _leaves(b[close + 1:end])
        else:
            v = re.search(r"([\w.>\[\]-]+)\s*=\s*(?:\([^)]*\)\s*)?$", prefix)
            if v:
                var = re.escape(v.group(1))
                call_end = _match_close(b, c.end() - 1, "(", ")")
                rest = b[call_end:]
                # first if that tests var, before var is reassigned
                reassign = re.search(rf"(?<![\w.>]){var}\s*=(?!=)", rest)
                limit = reassign.start() if reassign else len(rest)
                for ifs, b0, b1 in _if_branches(rest, lambda cond: re.search(rf"(?<![\w.>]){var}\b", cond) is not None):
                    if ifs > limit:
                        break
                    ok = (not need_exit) or _leaves(rest[b0:b1])
                    break
        if not ok:
            return False
    return True
# ---- end helpers ----


_WAIT_APIS = ["k_sem_take", "k_msleep", "k_sleep", "k_usleep", "k_event_wait",
              "k_poll", "k_condvar_wait", "k_msgq_get", "k_fifo_get", "k_busy_wait"]
_BLOCKING_WAITS = r"\b(?:k_sem_take|k_event_wait|k_poll|k_condvar_wait|k_msgq_get|k_fifo_get)\s*\("
_SIGNAL = re.compile(
    r"\b(?:k_sem_give|k_event_post|k_event_set|k_poll_signal_raise|k_condvar_signal"
    r"|k_condvar_broadcast|atomic_set|atomic_inc|atomic_set_bit|k_msgq_put|k_fifo_put)\s*\("
    r"|\b\w+(?:\[[^\]]*\]|->\w+|\.\w+)*\s*=(?!=)"
)


def _dns_timeout_arg(code: str) -> str | None:
    b = _blank(code)
    m = re.search(r"\bdns_resolve_name\s*\(", b)
    if not m:
        return None
    close = _match_close(b, m.end() - 1, "(", ")")
    args, depth, cur = [], 0, ""
    for ch in b[m.end():close]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    args.append(cur.strip())
    return args[-1] if len(args) >= 7 else None


def _timeout_is_finite(code: str, arg: str | None) -> bool:
    if arg is None:
        return True
    seen = set()
    while re.fullmatch(r"\(?\s*([A-Za-z_]\w*)\s*\)?", arg) and arg not in seen:
        seen.add(arg)
        name = re.fullmatch(r"\(?\s*([A-Za-z_]\w*)\s*\)?", arg).group(1)
        if name in ("SYS_FOREVER_MS", "K_FOREVER", "K_NO_WAIT"):
            return False
        d = re.search(rf"#define\s+{name}\s+(.+)", code)
        if not d:
            return True
        arg = d.group(1).split("/*")[0].split("//")[0].strip()
    if re.search(r"\b(?:SYS_FOREVER_MS|K_FOREVER|K_NO_WAIT)\b", arg):
        return False
    lit = re.fullmatch(r"\(?\s*(-?\s*\d+)[uUlL]*\s*\)?", arg)
    if lit and int(lit.group(1).replace(" ", "")) <= 0:
        return False
    return True


def _alldone_signals(code: str) -> bool:
    """The ALLDONE path wakes whatever main() blocks on."""
    b = _blank(code)
    if not re.search(_BLOCKING_WAITS, b) and not re.search(r"\bwhile\s*\(", b):
        return True  # main just sleeps for the timeout; nothing to wake
    for _name, body in function_bodies(b):
        if "DNS_EAI_ALLDONE" not in body:
            continue
        depth = [0] * (len(body) + 1)
        d = 0
        for i, ch in enumerate(body):
            if ch == "{":
                d += 1
            depth[i] = d
            if ch == "}":
                d -= 1
        regions = []
        for ifs, b0, b1 in _if_branches(body, lambda c: "DNS_EAI_ALLDONE" in c):
            regions.append((ifs, b0, b1))
        for m in re.finditer(r"\bcase\s+DNS_EAI_ALLDONE\s*:", body):
            stop = re.compile(r"\b(?:break|return)\b").search(body, m.end())
            end = stop.end() if stop else len(body)
            regions.append((m.start(), m.end(), end))
        if not regions:
            continue
        for start, b0, b1 in regions:
            region = body[b0:b1]
            if _SIGNAL.search(region):
                continue
            if re.search(r"\breturn\b", region):
                return False
            # fall through: an unconditional signal after the branch
            level = depth[start]
            ok = False
            for m in re.finditer(r"\breturn\b|" + _SIGNAL.pattern, body[b1:]):
                pos = b1 + m.start()
                level = min(level, min(depth[b1:pos + 1]) if pos >= b1 else level)
                if depth[pos] > level:
                    continue
                if m.group(0) == "return":
                    break
                ok = True
                break
            if not ok:
                return False
        return True
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DNS behavioral properties — timeout, error paths, no infinite waits."""
    details: list[CheckDetail] = []

    # Check 1: Timeout is not infinite (K_FOREVER or 0 means no timeout)
    # Context-aware: K_FOREVER is OK in k_sem_take/k_mutex_lock but NOT in
    # dns_resolve_name or other timeout-sensitive APIs.
    _timeout_sensitive_apis = [
        r"dns_resolve_name\s*\([^)]*K_FOREVER",
        r"dns_get_addr_info\s*\([^)]*K_FOREVER",
        r"k_sleep\s*\(\s*K_FOREVER\s*\)",
        r"zsock_poll\s*\([^)]*K_FOREVER",
    ]
    has_dangerous_forever = any(
        re.search(pat, generated_code) for pat in _timeout_sensitive_apis
    )
    # Also flag if K_FOREVER is the ONLY timeout macro used (no finite timeout at all)
    # Accept both literal digits and macro identifiers as finite timeout values
    has_any_finite_timeout = bool(re.search(
        r"K_MSEC\(\s*[1-9A-Z_]|K_SECONDS\(\s*[1-9A-Z_]|K_MINUTES\(\s*[1-9A-Z_]",
        generated_code
    ))
    has_k_forever = scoped_contains(generated_code, 'K_FOREVER', scope='code_only')
    has_zero_timeout = scoped_contains(generated_code, 'K_MSEC(0)', scope='code_only') or scoped_contains(generated_code, 'K_SECONDS(0)', scope='code_only')
    timeout_is_finite = (
        not has_dangerous_forever
        and not has_zero_timeout
        and (has_any_finite_timeout if has_k_forever else True)
    )
    details.append(
        CheckDetail(
            check_name="timeout_not_infinite",
            passed=timeout_is_finite,
            expected="DNS timeout is a finite value (not K_FOREVER or 0)",
            actual="finite" if timeout_is_finite else "infinite — DNS query may block forever",
            check_type="constraint",
        )
    )

    # Check 2: name-not-resolved statuses handled. Zephyr 4.1 reports an
    # NXDOMAIN / empty answer as DNS_EAI_NODATA and a server failure as
    # DNS_EAI_FAIL (resolve.c); DNS_EAI_NONAME is never delivered.
    has_nodata = scoped_contains(generated_code, 'DNS_EAI_NODATA', scope='code_only')
    has_fail = scoped_contains(generated_code, 'DNS_EAI_FAIL', scope='code_only')
    has_nxdomain = has_nodata and has_fail
    details.append(
        CheckDetail(
            check_name="nxdomain_handled",
            passed=has_nxdomain,
            expected="DNS_EAI_NODATA (no such name) and DNS_EAI_FAIL handled in callback",
            actual="present" if has_nxdomain else
            f"missing — {'DNS_EAI_NODATA' if not has_nodata else 'DNS_EAI_FAIL'} not handled",
            check_type="constraint",
        )
    )

    # Check 2b: resolved addresses arrive with DNS_EAI_INPROGRESS (the
    # callback is never called with status 0), so the address-printing path
    # must key on DNS_EAI_INPROGRESS.
    has_inprogress = scoped_contains(generated_code, 'DNS_EAI_INPROGRESS', scope='code_only')
    details.append(
        CheckDetail(
            check_name="inprogress_carries_address",
            passed=has_inprogress,
            expected="resolved address handled on DNS_EAI_INPROGRESS",
            actual="present" if has_inprogress else
            "missing — DNS_EAI_INPROGRESS not handled; addresses would be treated as errors",
            check_type="constraint",
        )
    )

    # Check 3: DNS_EAI_ALLDONE handled (signals query complete)
    has_alldone = scoped_contains(generated_code, 'DNS_EAI_ALLDONE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="alldone_handled",
            passed=has_alldone,
            expected="DNS_EAI_ALLDONE handled — marks end of results",
            actual="present" if has_alldone else "missing — query completion not detected",
            check_type="constraint",
        )
    )

    # Check 4: Error check on dns_resolve_name return value
    has_err_check = scoped_contains(generated_code, '< 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="resolve_error_checked",
            passed=has_err_check,
            expected="dns_resolve_name() return value checked for error",
            actual="present" if has_err_check else "missing — DNS call errors silently ignored",
            check_type="constraint",
        )
    )

    # Check 5: DNS_QUERY_TYPE_A used (correct query type for IPv4)
    has_query_type_a = scoped_contains(generated_code, 'DNS_QUERY_TYPE_A', scope='code_only')
    details.append(
        CheckDetail(
            check_name="query_type_a_used",
            passed=has_query_type_a,
            expected="DNS_QUERY_TYPE_A specified for A record lookup",
            actual="present" if has_query_type_a else "missing — query type not set",
            check_type="exact_match",
        )
    )

    # Check 6: the timeout actually passed to dns_resolve_name is finite
    finite_arg = _timeout_is_finite(generated_code, _dns_timeout_arg(generated_code))
    details.append(CheckDetail(
        check_name="resolve_timeout_arg_finite",
        passed=finite_arg,
        expected="dns_resolve_name() timeout argument is a positive finite value",
        actual="finite" if finite_arg else "SYS_FOREVER_MS / K_FOREVER / 0 passed as the DNS timeout",
        check_type="constraint",
    ))

    # Check 7: dns_resolve_name result checked and the error path returns
    resolve_checked = _result_checked(generated_code, "dns_resolve_name")
    details.append(CheckDetail(
        check_name="resolve_result_checked_and_returns",
        passed=resolve_checked,
        expected="dns_resolve_name() result tested, error path returns",
        actual="checked" if resolve_checked else "dns_resolve_name() result not checked / error path continues",
        check_type="constraint",
    ))

    # Check 8: main waits for the asynchronous result after submitting the query
    waits = ordered_in_call_flow(generated_code, ["dns_resolve_name"], _WAIT_APIS,
                                 second_anywhere_after=True)
    details.append(CheckDetail(
        check_name="waits_for_resolution",
        passed=waits,
        expected="after dns_resolve_name(), wait (k_sem_take / k_msleep / ...) for the callback",
        actual="waits" if waits else "returns without waiting for the DNS result",
        check_type="constraint",
    ))

    # Check 9: the DNS_EAI_ALLDONE path signals completion to the waiter
    alldone_sig = _alldone_signals(generated_code)
    details.append(CheckDetail(
        check_name="alldone_signals_completion",
        passed=alldone_sig,
        expected="DNS_EAI_ALLDONE path gives the semaphore / sets the flag main waits on",
        actual="signals" if alldone_sig else "ALLDONE returns without waking main (always times out)",
        check_type="constraint",
    ))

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
