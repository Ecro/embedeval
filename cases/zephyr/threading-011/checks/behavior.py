"""Behavioral checks for periodic control loop with deadline handling."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import strip_comments, strip_string_literals


_TIMING_API = r"(?:k_uptime_get(?:_32)?|k_uptime_ticks|k_cycle_get(?:_32|_64)?|sys_clock_gettime)"


def _time_is_late(cond: str, samples: set[str]) -> bool:
    """``cond`` holds when the time sample is past the other side
    (``now > next``, ``next <= now``, ``k_uptime_get() - t0 >= P``).

    A timing-API call in the condition is "now"; otherwise any time sample is.
    """
    api = rf"{_TIMING_API}\s*\(\s*\)"
    if re.search(api, cond):
        t = api
    else:
        t = "|".join(re.escape(n) for n in samples) or "(?!)"
    return bool(
        re.search(rf"(?:\b(?:{t}))[^<>=!&|?;]*(?<![-<>])>(?![>])", cond)
        or re.search(rf"(?<![<])<(?![<])=?[^<>=!&|?;]*\b(?:{t})", cond)
    )


def _timing_branches(code: str) -> list[str]:
    """Bodies of ``if`` statements that compare a time sample.

    A time sample is a variable assigned from a Zephyr timing API, or the
    expression ``k_uptime_get() - start`` itself. The variable names are the
    model's: the check used to list them (elapsed, duration, delta, ...), and
    an absolute-deadline loop (`if (now >= next_wake)`) failed both checks.
    A ``while`` counts too when it runs only while the time is past the other
    side (``while (now > next_slot) { next_slot += P; skipped++; }``); a
    busy-wait ``while (now < next)`` is not overrun handling.
    """
    clean = strip_string_literals(strip_comments(code))
    samples = set(
        re.findall(rf"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?{_TIMING_API}\s*\(", clean)
    )
    bodies = []
    for match in re.finditer(r"\b(if|while)\s*\(", clean):
        depth, i = 1, match.end()
        while i < len(clean) and depth:
            depth += {"(": 1, ")": -1}.get(clean[i], 0)
            i += 1
        cond = clean[match.end() : i - 1]
        if not re.search(r"[<>]=?", cond):
            continue
        uses_sample = any(re.search(rf"\b{name}\b", cond) for name in samples)
        if not (uses_sample or re.search(rf"{_TIMING_API}\s*\(", cond)):
            continue
        if match.group(1) == "while" and not _time_is_late(cond, samples):
            continue
        rest = clean[i:].lstrip()
        if rest.startswith("{"):
            depth, j = 1, 1
            while j < len(rest) and depth:
                depth += {"{": 1, "}": -1}.get(rest[j], 0)
                j += 1
            bodies.append(rest[1 : j - 1])
        else:
            bodies.append(rest.split(";", 1)[0])
    return bodies


def _block_spans(text: str, opener: str) -> list[tuple[int, int]]:
    """(start, end) of the brace block or statement after each ``opener`` match."""
    spans = []
    for m in re.finditer(opener, text):
        i = m.end()
        if text[m.end() - 1] == "(":
            depth = 1
            while i < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[i], 0)
                i += 1
        rest = text[i:].lstrip()
        start = len(text) - len(rest)
        if rest.startswith("{"):
            depth = 0
            for k in range(start, len(text)):
                depth += {"{": 1, "}": -1}.get(text[k], 0)
                if depth == 0:
                    break
            spans.append((start, k))
        else:
            end = text.find(";", start)
            spans.append((start, len(text) if end == -1 else end))
    return spans


def _schedule_not_rebased(code: str) -> list[str]:
    """Absolute-deadline variables an overrun never moves forward.

    A loop that advances ``next += PERIOD`` and sleeps until ``next`` must,
    after an iteration overruns, re-base ``next`` (``next = now + P``,
    ``next += missed * P``, ...) — otherwise every following iteration finds
    its deadline already past and the loop bursts to catch up. Accepted: any
    assignment to the deadline inside a conditional branch of the loop, or
    one computed from a time sample. Loops without an absolute deadline
    (relative sleeps, k_timer periods) are not affected.
    """
    clean = strip_string_literals(strip_comments(code))
    loops = _block_spans(clean, r"\b(?:for|while)\s*\(|\bdo\b")
    bad = []
    for start, end in loops:
        body = clean[start:end]
        # time samples taken inside this loop (a deadline initialised from
        # k_uptime_get() before the loop is not one)
        samples = set(
            re.findall(rf"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?{_TIMING_API}\s*\(", body)
        )
        deadlines = {
            m.group(1)
            for m in re.finditer(r"\b(\w+)\s*(?:\+=|=\s*\1\s*\+)", body)
        }
        for d in sorted(deadlines):
            later = "|".join(re.escape(t) for t in samples - {d}) or "(?!)"
            used_as_deadline = re.search(
                rf"K_TIMEOUT_ABS_\w+\s*\(\s*{d}\b"
                rf"|\b{d}\s*-\s*(?:{_TIMING_API}\s*\(|(?:{later})\b)",
                body,
            )
            if not used_as_deadline:
                continue
            branches = _block_spans(body, r"\bif\s*\(|\belse\b")
            # a catch-up loop driven by the clock (`while (now > next)`)
            # is a conditional branch too
            whiles = list(re.finditer(r"\bwhile\s*\(", body))
            for wm, span in zip(whiles, _block_spans(body, r"\bwhile\s*\(")):
                close = wm.end()
                depth = 1
                while close < len(body) and depth:
                    depth += {"(": 1, ")": -1}.get(body[close], 0)
                    close += 1
                if _time_is_late(body[wm.end() : close - 1], samples - {d}):
                    branches.append(span)
            assigns = [
                m for m in re.finditer(rf"\b{d}\s*(?:[-+]?=(?!=))\s*([^;]+);", body)
            ]
            rebased = any(
                any(s < m.start() < e for s, e in branches) for m in assigns
            ) or any(
                re.search(rf"{_TIMING_API}\s*\(", m.group(1))
                or any(re.search(rf"\b{t}\b", m.group(1)) for t in samples - {d})
                for m in assigns
            )
            if not rebased:
                bad.append(d)
    return sorted(set(bad))


def _timer_overrun_detected(code: str) -> bool:
    """Overrun detection without a time sample.

    Accepted: an overrun/miss counter bumped with an atomic op
    (``atomic_inc(&overrun_count)``), or a k_timer expiration count tested
    for more expirations than one period (``missed = k_timer_status_get(&t);
    if (missed > 0)``, ``if (expirations > 1)``) — a periodic k_timer counts
    the periods that passed while the loop was still busy. A test for zero
    expirations (timer stopped) is not overrun detection.
    """
    clean = strip_string_literals(strip_comments(code))
    if re.search(
        r"\batomic_(?:inc|add)\s*\(\s*&\s*\w*(?:deadline_miss|overrun|miss_count|over_time)\w*",
        clean,
        re.IGNORECASE,
    ):
        return True
    # k_timer_status_get() after the work: any expiration is a late period.
    # k_timer_status_sync() returns >= 1 on every normal wake-up: only a
    # count above one is late.
    late = {
        "get": r"(?:>\s*0|>=\s*1|!=\s*0)[uUlL]*\b",
        "sync": r"(?:>\s*1|>=\s*2)[uUlL]*\b",
    }
    for kind, test in late.items():
        status = rf"k_timer_status_{kind}\s*\([^()]*\)"
        names = re.findall(
            rf"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?{status}", clean
        )
        operands = "|".join([status] + [rf"\b{re.escape(n)}\b" for n in set(names)])
        for m in re.finditer(r"\bif\s*\(", clean):
            depth, i = 1, m.end()
            while i < len(clean) and depth:
                depth += {"(": 1, ")": -1}.get(clean[i], 0)
                i += 1
            if re.search(rf"(?:{operands})\s*{test}", clean[m.end() : i - 1]):
                return True
    return False


_PRIO_ARG = {"K_THREAD_DEFINE": 6, "k_thread_create": 7}


def _call_args(code: str, open_paren: int) -> list[str]:
    """Top-level comma-separated arguments of the call opened at ``open_paren``."""
    depth, args, cur = 0, [], ""
    for ch in code[open_paren:]:
        if ch == "(":
            depth += 1
            if depth == 1:
                continue
        elif ch == ")":
            depth -= 1
            if depth == 0:
                args.append(cur)
                break
        if ch == "," and depth == 1:
            args.append(cur)
            cur = ""
        else:
            cur += ch
    return [a.strip() for a in args]


def _priority_value(code: str, expr: str, depth: int = 0) -> int | None:
    """Numeric Zephyr priority of ``expr`` (None when it cannot be resolved)."""
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    if depth > 5 or not expr:
        return None
    number = re.fullmatch(r"(-?)\s*(\d+)[uUlL]*", expr)
    if number:
        return -int(number.group(2)) if number.group(1) else int(number.group(2))
    if re.fullmatch(r"K_PRIO_COOP\s*\(.*\)", expr, re.DOTALL):
        return -1
    if re.fullmatch(r"K_HIGHEST(?:_APPLICATION)?_THREAD_PRIO", expr):
        return -1
    preempt = re.fullmatch(r"K_PRIO_PREEMPT\s*\((.*)\)", expr, re.DOTALL)
    if preempt:
        return _priority_value(code, preempt.group(1), depth + 1)
    if re.fullmatch(r"[A-Za-z_]\w*", expr):
        define = re.search(rf"^\s*#\s*define\s+{expr}\s+(.+?)\s*$", code, re.MULTILINE)
        if define:
            return _priority_value(code, define.group(1), depth + 1)
    return None


def _thread_priorities(code: str) -> list[int | None]:
    """Resolved priority of every K_THREAD_DEFINE / k_thread_create."""
    values: list[int | None] = []
    for api, idx in _PRIO_ARG.items():
        for match in re.finditer(rf"\b{api}\s*\(", code):
            args = _call_args(code, match.end() - 1)
            if len(args) > idx:
                values.append(_priority_value(code, args[idx]))
    return values


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate deadline miss detection in periodic control loop."""
    details: list[CheckDetail] = []

    # Check 1: Uses timing measurement API
    # A periodic k_timer's expiration count is a measurement too: reading
    # it (`missed = k_timer_status_get(&t)`, `if (k_timer_status_sync(&t) > 1)`)
    # tells how many periods passed. A bare k_timer_status_sync() wait is not.
    timing_code = strip_string_literals(strip_comments(generated_code))
    has_timing = bool(re.search(
        r"\b(?:k_uptime_\w+|k_cycle_get\w*|sys_clock_gettime|k_timer_remaining_\w+)\s*\(",
        timing_code,
    )) or bool(re.search(
        r"(?:=|[<>!]=?|\(|&&|\|\|)\s*(?:\(\s*\w+\s*\)\s*)?k_timer_status_(?:get|sync)\s*\(",
        timing_code,
    ))
    details.append(
        CheckDetail(
            check_name="timing_measurement_used",
            passed=has_timing,
            expected="Timing API used to measure iteration duration",
            actual="present" if has_timing else "MISSING (no timing measurement)",
            check_type="constraint",
        )
    )

    # Check 2: Deadline miss detection — compares elapsed vs period
    has_deadline_check = bool(re.search(
        r'(elapsed|duration|delta|diff|exec_time|dt)\s*[>>=]+\s*'
        r'(PERIOD|DEADLINE|period|deadline|K_MSEC|10|CONTROL)',
        generated_code,
    )) or bool(re.search(
        # A miss/overrun counter that is actually incremented — merely
        # declaring `deadline_misses` used to be enough.
        r'\b\w*(?:deadline_miss|overrun|miss_count|over_time)\w*\s*(?:\+\+|\+=)',
        strip_string_literals(strip_comments(generated_code)), re.IGNORECASE,
    )) or bool(re.search(
        r'remaining\s*<=?\s*0',
        generated_code,
    )) or bool(re.search(
        r'if\s*\([^)]*remaining\s*>\s*0[^)]*\)\s*\{[^}]*\}\s*else\b',
        generated_code, re.DOTALL,
    ))
    timing_branches = _timing_branches(generated_code)
    has_deadline_check = (
        has_deadline_check
        or bool(timing_branches)
        or _timer_overrun_detected(generated_code)
    )
    details.append(
        CheckDetail(
            check_name="deadline_miss_detected",
            passed=has_deadline_check,
            expected="Deadline miss detection (elapsed > period comparison)",
            actual="present" if has_deadline_check
            else "MISSING (no deadline overrun detection)",
            check_type="constraint",
        )
    )

    # Check 3: Corrective action on deadline miss — requires an if-branch
    # that checks elapsed/duration/overrun, or a deadline miss counter
    has_corrective = bool(re.search(
        r'if\s*\([^)]*(?:elapsed|duration|delta|overrun|miss)[^)]*\)\s*\{',
        generated_code,
    )) or bool(re.search(
        r'\b\w*(?:deadline_miss|overrun|miss_count)\w*\s*(?:\+\+|\+=)',
        strip_string_literals(strip_comments(generated_code)), re.IGNORECASE,
    )) or bool(re.search(
        # `remaining > 0` guards the sleep, not a miss: only <= / < counts here
        # (the `> 0 {...} else {...}` form below covers the else-branch action)
        r'if\s*\([^)]*remaining\s*<=?\s*0[^)]*\)\s*\{',
        generated_code,
    )) or bool(re.search(
        r'if\s*\([^)]*remaining\s*>\s*0[^)]*\)\s*\{[^}]*\}\s*else\s*\{',
        generated_code, re.DOTALL,
    )) or any(body.strip() for body in timing_branches)
    details.append(
        CheckDetail(
            check_name="deadline_miss_action",
            passed=has_corrective,
            expected="Corrective action branch on deadline miss",
            actual="present" if has_corrective
            else "MISSING (no corrective action on overrun)",
            check_type="constraint",
        )
    )

    # Check 4: Period defined as constant (not magic number in sleep call)
    has_period_def = bool(re.search(
        r'#define\s+\w*(PERIOD|INTERVAL|CYCLE)\w*\s+',
        generated_code, re.IGNORECASE
    )) or bool(re.search(
        r'(?:const|static)\s+.*(?:period|interval)',
        generated_code, re.IGNORECASE
    ))
    details.append(
        CheckDetail(
            check_name="period_defined_as_constant",
            passed=has_period_def,
            expected="Period defined as named constant",
            actual="present" if has_period_def
            else "missing (period should not be magic number)",
            check_type="constraint",
        )
    )

    # Check 5: High priority thread (negative or <= 5 for Zephyr preemptive)
    # The priority argument of K_THREAD_DEFINE (index 6) or k_thread_create
    # (index 7) is resolved through #defines and Zephyr's priority macros:
    # K_PRIO_COOP(n) is always negative (cooperative, above every preemptive
    # thread), K_PRIO_PREEMPT(n) is n. The old check resolved only a define
    # whose body was a bare number.
    prio_values = _thread_priorities(strip_comments(generated_code))
    has_high_prio = any(v is not None and v <= 5 for v in prio_values)
    details.append(
        CheckDetail(
            check_name="high_priority_thread",
            passed=has_high_prio,
            expected="Control loop thread has high priority (<=5 or negative)",
            actual=f"resolved priorities={prio_values}",
            check_type="constraint",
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

    # Check: an overrun re-bases an absolute schedule (the prompt's overrun
    # requirement). Without it, the iterations after a long one find their
    # deadlines already past and run back-to-back.
    stale = _schedule_not_rebased(generated_code)
    details.append(CheckDetail(
        check_name="overrun_rebases_schedule",
        passed=not stale,
        expected="After an overrun the next deadline is moved forward (no catch-up burst)",
        actual="ok" if not stale else f"deadline never re-based on overrun: {stale}",
        check_type="constraint",
    ))

    return details
