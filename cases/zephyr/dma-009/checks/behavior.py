"""Behavioral checks for DMA transfer abort and error recovery."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    api_called_repeatedly,
    blank_comments,
    function_bodies,
    check_no_cross_platform_apis,
    ordered_in_call_flow,
    reached_in_same_loop,
    strip_comments,
)
from embedeval.check_utils import scoped_contains


# ---------------------------------------------------------------------------
# Safety checks (2026-12-09): bounded wait, retry after abort, reconfigure
# and clear the completion signal on every retry, callback errors honoured.
# ---------------------------------------------------------------------------

_WAITS = ("k_sem_take", "k_event_wait", "k_event_wait_all", "k_poll",
          "k_condvar_wait", "k_msgq_get", "k_fifo_get", "k_queue_get")
_GIVES = ("k_sem_give", "k_event_post", "k_event_set", "k_poll_signal_raise",
          "k_condvar_signal", "k_condvar_broadcast", "k_msgq_put", "k_fifo_put")
_CLEARS = ("k_sem_reset", "k_sem_init", "k_event_clear", "k_event_set",
           "k_poll_signal_reset", "k_poll_signal_init", "atomic_clear", "atomic_set",
           "atomic_clear_bit", "k_msgq_purge")
_CONFIGS = ("dma_config", "dma_configure")


def _clean(code: str) -> str:
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code
    )


def _close_of(text: str, open_pos: int, pair: str = "()") -> int:
    depth = 0
    for i in range(open_pos, len(text)):
        if text[i] == pair[0]:
            depth += 1
        elif text[i] == pair[1]:
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _args(text: str, open_paren: int) -> list[str]:
    inner = text[open_paren + 1 : _close_of(text, open_paren)]
    parts, depth, cur = [], 0, ""
    for ch in inner:
        depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return parts


def _loops(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in re.finditer(r"\b(for|while)\s*\(|\bdo\b", text):
        pos = _close_of(text, m.end() - 1) + 1 if m.group(1) else m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos < len(text) and text[pos] == "{":
            spans.append((pos, _close_of(text, pos, "{}")))
        elif pos < len(text) and text[pos] != ";":
            end = text.find(";", pos)
            spans.append((pos, len(text) if end == -1 else end))
    return spans


class _Prog:
    def __init__(self, code: str):
        self.text = _clean(code)
        self.bodies = dict(function_bodies(self.text))
        self.callbacks = [c for c in dict.fromkeys(
            re.findall(r"\bdma_callback\s*=\s*&?\s*(\w+)", self.text)) if c in self.bodies]

    def reachers(self, apis, depth: int = 3) -> set[str]:
        """``apis`` plus every function that (transitively) calls one."""
        names = set(apis)
        for _ in range(depth):
            for name, body in self.bodies.items():
                if name not in names and any(
                    re.search(rf"\b{re.escape(a)}\s*\(", body) for a in names
                ):
                    names.add(name)
        return names

    def sites(self, text: str, names: set[str]) -> list[int]:
        return [m.start() for m in re.finditer(r"\b(\w+)\s*\(", text)
                if m.group(1) in names]

    def retry_loops(self):
        """(function, body, start, end) of loops reaching dma_stop and dma_start."""
        stop = self.reachers(["dma_stop"])
        start = self.reachers(["dma_start"])
        for name, body in self.bodies.items():
            if name in self.callbacks:
                continue
            for s, e in _loops(body):
                seg = body[s:e]
                if self.sites(seg, stop) and self.sites(seg, start):
                    yield name, body, s, e


def completion_wait_bounded(code: str) -> bool:
    """No wait on the completion signal uses K_FOREVER (#defines resolved)."""
    prog = _Prog(code)
    given = set()
    for cb in prog.callbacks:
        for m in re.finditer(r"\b(?:%s)\s*\(" % "|".join(_GIVES), prog.bodies[cb]):
            first = _args(prog.bodies[cb], m.end() - 1)[0].lstrip("&").strip()
            given.add(re.sub(r"\s+", "", first))
    for m in re.finditer(r"\b(%s)\s*\(" % "|".join(_WAITS), prog.text):
        args = _args(prog.text, m.end() - 1)
        obj = re.sub(r"\s+", "", args[0].lstrip("&").strip()) if args else ""
        if given and obj not in given:
            continue
        timeout = args[-1] if args else ""
        for _ in range(4):
            d = re.search(rf"^\s*#\s*define\s+{re.escape(timeout)}\s+(.+?)\s*$",
                          prog.text, re.MULTILINE) if re.fullmatch(r"\w+", timeout) else None
            if not d:
                break
            timeout = d.group(1).strip()
        if re.fullmatch(r"\(?\s*K_FOREVER\s*\)?", timeout):
            return False
    return True


_DURATIONS = re.compile(
    r"\(?\s*(?:K_(?:MSEC|SECONDS|USEC|NSEC|TICKS|MINUTES|HOURS|CYC)|Z_TIMEOUT_\w+"
    r"|K_TIMEOUT_ABS_\w+|SYS_TIMEOUT_MS)\s*\("
)


def _resolve_timeout(text: str, timeout: str) -> str:
    for _ in range(4):
        d = re.search(rf"^\s*#\s*define\s+{re.escape(timeout)}\s+(.+?)\s*$",
                      text, re.MULTILINE) if re.fullmatch(r"\w+", timeout) else None
        if not d:
            break
        timeout = d.group(1).strip()
    return timeout


def _ternary_arms(expr: str) -> list[str]:
    """``c ? a : b`` -> [a, b] (top level only); anything else -> [expr]."""
    depth, q = 0, -1
    for i, ch in enumerate(expr):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and ch == "?" and q == -1:
            q = i
        elif depth == 0 and ch == ":" and q != -1:
            return [expr[q + 1 : i].strip(), expr[i + 1 :].strip()]
    return [expr]


def bounded_wait_present(code: str) -> bool:
    """Some wait call is given a finite duration (#defines resolved).

    A conditional timeout (``inject ? K_NO_WAIT : XFER_TIMEOUT``, a forced
    timeout for testing) counts when one arm is a duration and none waits
    forever.
    """
    text = _clean(code)
    for m in re.finditer(r"\b(%s)\s*\(" % "|".join(_WAITS), text):
        args = _args(text, m.end() - 1)
        timeout = _resolve_timeout(text, args[-1].strip() if args else "")
        arms = [_resolve_timeout(text, a) for a in _ternary_arms(timeout)]
        if any(re.fullmatch(r"\(?\s*K_FOREVER\s*\)?", a) for a in arms):
            continue
        if any(_DURATIONS.match(a) for a in arms):
            return True
    return False


def _strip_nested(text: str) -> str:
    """Top-level statements only: nested {...} blocks and the bodies of
    brace-less if/else/loops are dropped (a `return` there is conditional)."""
    out, depth = [], 0
    for ch in text:
        if ch == "{":
            if depth == 0:
                out.append("{}")
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    flat = "".join(out)
    while True:
        m = re.search(r"\b(?:if|while|for)\s*\(", flat)
        if not m:
            break
        close = _close_of(flat, m.end() - 1)
        rest = flat[close + 1 :]
        body = re.match(r"\s*(\{\}|[^;]*;)", rest)
        cut = close + 1 + (body.end() if body else 0)
        flat = flat[: m.start()] + flat[cut:]
    return re.sub(r"\belse\b\s*(?:\{\}|[^;]*;)", "", flat)


def _if_condition_end(body: str, site: int) -> int:
    """Index of the ')' closing the if-condition that contains ``site``, or -1."""
    depth = 0
    for i in range(site - 1, -1, -1):
        ch = body[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            if depth == 0:
                if re.search(r"\bif\s*$", body[:i]):
                    return _close_of(body, i)
                continue  # an enclosing call's or expression's paren
            depth -= 1
        elif ch in ";{}":
            break
    return -1


def retry_after_abort(code: str) -> bool:
    """Some abort (dma_stop) is followed by another transfer attempt."""
    prog = _Prog(code)
    stop = prog.reachers(["dma_stop"])
    start = prog.reachers(["dma_start"])
    called = {m.group(1) for b in prog.bodies.values() for m in re.finditer(r"\b(\w+)\s*\(", b)}
    for name, body in prog.bodies.items():
        if name in prog.callbacks:
            continue
        # A function that is itself an aborting step (called from elsewhere)
        # is judged by its caller, unless it holds the retry loop: a wrapper
        # looping `while (attempt() == -EAGAIN)` retries after the abort.
        nested_step = name in stop and name in called
        for site in prog.sites(body, stop - {name}):
            # rest of the innermost enclosing block
            depth, end = 0, len(body)
            for i in range(site, len(body)):
                if body[i] == "{":
                    depth += 1
                elif body[i] == "}":
                    if depth == 0:
                        end = i
                        break
                    depth -= 1
            semi = body.find(";", site)
            cond = _if_condition_end(body, site)
            if cond != -1:
                # `if (abort() < 0) { ...; return; }`: the block is the
                # failure branch; what follows the whole if statement is the
                # path taken after a successful abort.
                after = re.match(r"\s*\{", body[cond + 1 :])
                semi = (_close_of(body, cond + after.end(), "{}") if after
                        else body.find(";", cond))
            tail = _strip_nested(body[(semi + 1 if semi != -1 else site):end])
            if re.search(r"\breturn\b", tail):
                continue
            in_loop = any(s < site <= e and prog.sites(body[s:e], start)
                          for s, e in _loops(body))
            if in_loop:
                return True
            if nested_step:
                continue
            if prog.sites(body[site:], start - {name}):
                return True
    return False


def _first_attempt_guard(cond: str, counters: set[str]) -> bool:
    return any(re.search(
        rf"\b{re.escape(v)}\s*(?:==\s*[01]\b|<=?\s*[01]\b)|!\s*{re.escape(v)}\b"
        rf"|\b[01]\s*==\s*{re.escape(v)}\b", cond) for v in counters)


def reconfigured_every_retry(code: str) -> bool:
    """In the retry loop, the channel is reconfigured on every attempt,
    not only on the first one (no `attempt == 0 ?` / `if (!attempt)` guard)."""
    prog = _Prog(code)
    configs = prog.reachers(_CONFIGS)
    for name, body, s, e in prog.retry_loops():
        seg = body[s:e]
        header = body[max(0, body.rfind("for", 0, s) - 1): s]
        counters = set(re.findall(r"\bfor\s*\(\s*(?:\w+\s+)?(\w+)\s*=", header))
        counters |= {a or b for a, b in re.findall(r"(\w+)\s*\+\+|\+\+\s*(\w+)", seg)}
        sites = prog.sites(seg, configs - {name})
        if not sites:
            continue
        for site in sites:
            stmt = max(seg.rfind(";", 0, site), seg.rfind("{", 0, site),
                       seg.rfind("}", 0, site)) + 1
            prefix = seg[stmt:site]
            guarded = "?" in prefix and _first_attempt_guard(prefix, counters)
            guarded |= bool(re.search(r"\bif\s*\(", prefix)) and _first_attempt_guard(prefix, counters)
            # enclosing braced if-blocks inside the loop
            depth = 0
            for i in range(site - 1, -1, -1):
                if seg[i] == "}":
                    depth += 1
                elif seg[i] == "{":
                    if depth == 0:
                        head = seg[:i].rstrip()
                        if head.endswith(")"):
                            d, j = 0, len(head) - 1
                            while j >= 0:
                                d += {")": 1, "(": -1}.get(head[j], 0)
                                if d == 0:
                                    break
                                j -= 1
                            if re.search(r"\bif\s*$", head[:j]) and _first_attempt_guard(
                                head[j:], counters
                            ):
                                guarded = True
                    else:
                        depth -= 1
            if not guarded:
                return True
        return False
    return True


def completion_signal_cleared_per_retry(code: str) -> bool:
    """A retry loop clears the completion signal before waiting again, so a
    late completion of the aborted transfer cannot satisfy the retry."""
    prog = _Prog(code)
    if not any(re.search(r"\b(?:%s)\s*\(" % "|".join(_GIVES), prog.bodies[cb])
               for cb in prog.callbacks):
        return True  # flag-based completion: nothing latches across attempts
    if re.search(r"\bk_sem_take\s*\([^;]*K_NO_WAIT", prog.text):
        return True  # drained explicitly
    clears = prog.reachers(_CLEARS)
    for name, body, s, e in prog.retry_loops():
        if not prog.sites(body[s:e], clears - {name}):
            return False
    return True


def callback_errors_not_counted(code: str) -> bool:
    """A transfer whose callback reported an error is never treated as done:
    the callback tests its status, or the status it stores is tested after
    every wait for completion."""
    prog = _Prog(code)
    if not prog.callbacks:
        return True
    stored: list[str] = []
    for cb in prog.callbacks:
        sig = re.search(rf"\b{re.escape(cb)}\s*\(([^)]*)\)\s*\{{", prog.text)
        if not sig:
            return True
        status = re.findall(r"(\w+)\s*$", sig.group(1).strip())
        if not status:
            return True
        st = re.escape(status[0])
        body = prog.bodies[cb]
        if re.search(rf"\b{st}\s*(?:==|!=|<=|>=|<|>|\?)|(?:==|!=|<|>)\s*{st}\b"
                     rf"|[!(]\s*{st}\s*[)&|]|\bswitch\s*\(\s*{st}\b", body):
            continue
        m = re.search(rf"([A-Za-z_][\w.\->\[\]]*)\s*=\s*{st}\s*;", body) or re.search(
            rf"\batomic_set\s*\(\s*&\s*([A-Za-z_][\w.\->]*)\s*,\s*{st}\s*\)", body)
        if not m:
            return True  # status not stored anywhere we can follow
        stored.append(m.group(1))
    if not stored:
        return True
    pats = []
    for g in stored:
        gr = re.escape(g)
        pats.append(rf"{gr}\s*\)?\s*(?:==|!=|<=|>=|<|>)|(?:==|!=|<|>)\s*(?:atomic_get\s*\(\s*&\s*)?{gr}\b"
                    rf"|[!(]\s*(?:atomic_get\s*\(\s*&\s*)?{gr}\s*\)?\s*[)&|]")
    bodies = prog.bodies
    for name, body in bodies.items():
        if name in prog.callbacks:
            continue
        waits = [m.start() for m in re.finditer(r"\b(?:%s)\s*\(" % "|".join(_WAITS), body)]
        for i, w in enumerate(waits):
            window = body[w: waits[i + 1] if i + 1 < len(waits) else len(body)]
            for c in re.finditer(r"\b(\w+)\s*\(", window):
                if c.group(1) in bodies and c.group(1) != name:
                    window += bodies[c.group(1)]
            names = list(stored) + re.findall(
                r"(\w+)\s*=[^=;][^;]*\b(?:%s)\b" % "|".join(re.escape(g) for g in stored), window)
            tested = any(re.search(p, window) for p in pats) or any(
                re.search(rf"\b{re.escape(n)}\s*(?:==|!=|<=|>=|<|>)|[!(]\s*{re.escape(n)}\s*[)&|]",
                          window) for n in names[len(stored):])
            if not tested and _status_returned_and_tested(prog, name, window, stored):
                tested = True
            if not tested:
                return False
    return True


def _status_returned_and_tested(prog, name: str, window: str, stored: list[str]) -> bool:
    """The wait's function returns the stored status (`return cb_status;`) and
    every caller tests what it returns before going on."""
    if name == "main" or not any(re.search(
            rf"\breturn\s*\(?\s*(?:atomic_get\s*\(\s*&\s*)?{re.escape(g)}\s*\)?\s*\)?\s*;",
            window) for g in stored):
        return False
    callers = 0
    for other, body in prog.bodies.items():
        if other == name or other in prog.callbacks:
            continue
        for c in re.finditer(rf"\b{re.escape(name)}\s*\(", body):
            callers += 1
            before = body[max(0, c.start() - 40):c.start()]
            close = _close_of(body, c.end() - 1)
            after = body[close + 1:close + 12] if close != -1 else ""
            if re.search(r"\b(?:if|while)\s*\(\s*!?\s*$", before) or re.match(
                    r"\s*(?:==|!=|<=|>=|<|>)", after):
                continue
            a = re.search(r"(\w+)\s*=\s*$", before)
            if not a:
                return False
            rest = body[close + 1:]
            v = re.escape(a.group(1))
            nxt = re.search(rf"\b{v}\s*=[^=]", rest)
            scope = rest[:nxt.start()] if nxt else rest
            test = re.search(rf"\b{v}\s*(?:==|!=|<=|>=|<|>)|[!(]\s*{v}\s*[)&|]"
                             rf"|(?:==|!=|<|>)\s*{v}\b|\bswitch\s*\(\s*{v}\b", scope)
            done = re.search(r"\w*complet\w*\s*(?:\+\+|\+=)|\+\+\s*[\w.\->]*complet",
                             scope)
            if not test or (done and done.start() < test.start()):
                return False
    return callers > 0


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA abort/recovery behavioral properties and domain invariants."""
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: dma_stop called (the key abort API — LLM must know this)
    has_dma_stop = "dma_stop" in stripped
    details.append(
        CheckDetail(
            check_name="dma_stop_called",
            passed=has_dma_stop,
            expected="dma_stop() called to abort in-progress transfer",
            actual="present" if has_dma_stop else "missing — no abort mechanism",
            check_type="exact_match",
        )
    )

    # Check 2: dma_config called after dma_stop (reconfigure before retry)
    # A dma_config() *call* must run after dma_stop(): later in the call
    # flow, or in the same retry loop (configured at the top, aborted at
    # the bottom, reconfigured on the next pass). The old text search
    # matched `struct dma_config`, `setup_dma_config` and printk strings,
    # and missed a stop helper defined below the code that reconfigures.
    stop_apis = ["dma_stop"]
    config_apis = ["dma_config"]
    config_after_stop = ordered_in_call_flow(
        generated_code, stop_apis, config_apis, second_anywhere_after=True
    ) or reached_in_same_loop(generated_code, stop_apis, config_apis)
    details.append(
        CheckDetail(
            check_name="dma_config_after_stop",
            passed=config_after_stop,
            expected="dma_config() called after dma_stop() to reconfigure channel",
            actual="correct order"
            if config_after_stop
            else "missing reconfiguration after stop",
            check_type="constraint",
        )
    )

    # Check 3: Timeout mechanism present (a bounded wait OR k_poll OR timer).
    # The timeout argument is resolved through #defines
    # (`#define XFER_TIMEOUT K_MSEC(500)`).
    has_sem_timeout = bounded_wait_present(generated_code)
    has_k_poll = scoped_contains(generated_code, 'k_poll', scope='code_only')
    has_timer = scoped_contains(generated_code, 'k_timer', scope='code_only')
    has_timeout = has_sem_timeout or has_k_poll or has_timer
    details.append(
        CheckDetail(
            check_name="timeout_mechanism_present",
            passed=has_timeout,
            expected="Timeout mechanism (k_sem_take with timeout, k_poll, or k_timer)",
            actual="present" if has_timeout else "missing — no timeout detection",
            check_type="constraint",
        )
    )

    # Check 4: Error/status checked in DMA callback or after operations
    has_status_check = bool(
        re.search(
            r"status\s*[!=<>]|status\s*==|err\s*[!=<>]|ret\s*[!=<>]|< 0",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="error_status_checked",
            passed=has_status_check,
            expected="Error/status checked after DMA operations or in callback",
            actual="present" if has_status_check else "missing — no error handling",
            check_type="constraint",
        )
    )

    # Check 5: Statistics tracking (counter variables for completions/timeouts)
    has_counter = bool(
        re.search(
            r"completion_count|timeout_count|abort_count|completions|timeouts|stats|"
            r"success_count|fail_count|retry_count|count\s*\+\+|count\s*\+=",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="statistics_tracking",
            passed=has_counter,
            expected="Transfer statistics tracked (completion/timeout/abort counts)",
            actual="present" if has_counter else "missing — no statistics tracking",
            check_type="constraint",
        )
    )

    # Check 6: dma_start can run again after an abort (initial + retry).
    # A control-flow property: a retry loop around a dma_setup_and_start()
    # helper restarts the channel with a single dma_start( spelling, while
    # two spellings on a path that runs once do not. Counting tokens got both
    # wrong.
    has_restart = api_called_repeatedly(generated_code, "dma_start")
    details.append(
        CheckDetail(
            check_name="dma_start_called_twice",
            passed=has_restart,
            expected=(
                "dma_start() reachable more than once (retry loop, helper "
                "called on retry, or separate initial + retry calls)"
            ),
            actual="restart path present"
            if has_restart
            else "dma_start runs at most once — no retry after abort",
            check_type="constraint",
        )
    )

    # Check 7: Transfer size of 256 bytes
    has_256 = bool(re.search(r"256|0x100", generated_code))
    details.append(
        CheckDetail(
            check_name="transfer_size_256",
            passed=has_256,
            expected="Transfer size of 256 bytes as specified",
            actual="present" if has_256 else "missing — wrong transfer size",
            check_type="constraint",
        )
    )

    bounded = completion_wait_bounded(generated_code)
    details.append(CheckDetail(
        check_name="completion_wait_bounded",
        passed=bounded,
        expected="every wait for transfer completion has a finite timeout (no K_FOREVER)",
        actual="bounded" if bounded else "a completion wait uses K_FOREVER; the abort path can never run",
        check_type="constraint",
    ))

    retried = retry_after_abort(generated_code)
    details.append(CheckDetail(
        check_name="retry_after_abort",
        passed=retried,
        expected="after an abort (dma_stop) the transfer is attempted again",
        actual="retried" if retried else "abort path returns/ends without another attempt",
        check_type="constraint",
    ))

    reconfig = reconfigured_every_retry(generated_code)
    details.append(CheckDetail(
        check_name="reconfigured_every_retry",
        passed=reconfig,
        expected="the retry loop reconfigures the channel on every attempt, not only the first",
        actual="every attempt" if reconfig else "dma_config guarded to the first attempt only",
        check_type="constraint",
    ))

    cleared = completion_signal_cleared_per_retry(generated_code)
    details.append(CheckDetail(
        check_name="completion_signal_cleared_per_retry",
        passed=cleared,
        expected="the completion signal is reset/drained in the retry loop before waiting again",
        actual="cleared" if cleared else "stale completion from an aborted transfer can satisfy the retry",
        check_type="constraint",
    ))

    errors_ok = callback_errors_not_counted(generated_code)
    details.append(CheckDetail(
        check_name="callback_error_not_counted_as_completion",
        passed=errors_ok,
        expected="a callback error status is tested (in the callback or after each wait) before counting a completion",
        actual="tested" if errors_ok else "callback status stored but never tested after a wait",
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
