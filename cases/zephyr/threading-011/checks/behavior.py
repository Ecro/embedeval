"""Behavioral checks for periodic control loop with deadline handling."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import strip_comments, strip_string_literals


_TIMING_API = r"(?:k_uptime_get(?:_32)?|k_uptime_ticks|k_cycle_get(?:_32|_64)?|sys_clock_gettime)"


def _timing_branches(code: str) -> list[str]:
    """Bodies of ``if`` statements that compare a time sample.

    A time sample is a variable assigned from a Zephyr timing API, or the
    expression ``k_uptime_get() - start`` itself. The variable names are the
    model's: the check used to list them (elapsed, duration, delta, ...), and
    an absolute-deadline loop (`if (now >= next_wake)`) failed both checks.
    """
    clean = strip_string_literals(strip_comments(code))
    samples = set(
        re.findall(rf"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?{_TIMING_API}\s*\(", clean)
    )
    bodies = []
    for match in re.finditer(r"\bif\s*\(", clean):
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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate deadline miss detection in periodic control loop."""
    details: list[CheckDetail] = []

    # Check 1: Uses timing measurement API
    has_timing = any(api in generated_code for api in [
        "k_uptime_get", "k_cycle_get_32", "k_cycle_get",
        "k_uptime_ticks", "sys_clock_gettime",
    ])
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
    has_deadline_check = has_deadline_check or bool(timing_branches)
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
    # K_THREAD_DEFINE(name, stack_size, entry, p1, p2, p3, prio, options, delay)
    # Priority is argument 7 (index 6), so skip 6 comma-separated args first.
    priority_match = re.search(
        r'K_THREAD_DEFINE\s*\([^,]+,[^,]+,[^,]+,[^,]+,[^,]+,[^,]+,\s*([^,]+),',
        generated_code,
        re.DOTALL,
    )
    if not priority_match:
        # k_thread_create(tid, stack, stack_sz, entry, p1, p2, p3, prio, ...)
        # Priority is argument 8 (index 7).
        priority_match = re.search(
            r'k_thread_create\s*\([^,]+,[^,]+,[^,]+,[^,]+,[^,]+,[^,]+,[^,]+,\s*([^,]+),',
            generated_code,
            re.DOTALL,
        )

    has_high_prio = False
    if priority_match:
        prio_str = priority_match.group(1).strip()
        # Negative values or small positive = high priority
        try:
            prio_val = int(prio_str)
            has_high_prio = prio_val <= 5
        except ValueError:
            # It's a #define — resolve its numeric value and compare
            define_match = re.search(
                r'#define\s+' + re.escape(prio_str) + r'\s+(-?\d+)',
                generated_code,
            )
            if define_match:
                has_high_prio = int(define_match.group(1)) <= 5

    details.append(
        CheckDetail(
            check_name="high_priority_thread",
            passed=has_high_prio,
            expected="Control loop thread has high priority (<=5 or negative)",
            actual="high priority" if has_high_prio
            else "priority not verified as high",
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

    return details
