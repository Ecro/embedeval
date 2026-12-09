"""Behavioral checks for flash-wear-aware persistent data logger."""

import re

from embedeval.check_utils import (
    blank_comments,
    check_no_cross_platform_apis,
    function_bodies,
    has_api_call,
    resolve_define,
    strip_comments,
)
from embedeval.models import CheckDetail


_PERSIST_APIS = {"nvs_write", "settings_save_one", "settings_save", "settings_runtime_set"}


def _blank_noise(code: str) -> str:
    """Blank comments and string-literal contents, keeping offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)


def _paren_end(code: str, open_paren: int) -> int:
    depth = 0
    for i in range(open_paren, len(code)):
        depth += {"(": 1, ")": -1}.get(code[i], 0)
        if depth == 0:
            return i
    return len(code)


def _brace_end(code: str, open_brace: int) -> int:
    depth = 0
    for i in range(open_brace, len(code)):
        depth += {"{": 1, "}": -1}.get(code[i], 0)
        if depth == 0:
            return i
    return len(code)


def _reaches(body: str, bodies: dict[str, str], depth: int = 3, seen: frozenset = frozenset()) -> bool:
    """True when ``body`` calls a persist API directly or through helpers."""
    for match in re.finditer(r"\b(\w+)\s*\(", body):
        name = match.group(1)
        if name in _PERSIST_APIS:
            return True
        if depth > 0 and name in bodies and name not in seen:
            if _reaches(bodies[name], bodies, depth - 1, seen | {name}):
                return True
    return False


def _const(code: str, token: str) -> int | None:
    token = token.strip().strip("()").strip()
    literal = re.fullmatch(r"(\d+)[uUlL]*", token)
    if literal:
        return int(literal.group(1))
    return resolve_define(code, token) if re.fullmatch(r"[A-Za-z_]\w*", token) else None


def _counter_bound(code: str, cond: str, region: str) -> bool:
    """``cond`` compares a counter that ``region`` steps (++/--/+=/-=) with a
    constant, unless a constant-only conjunct (``MAX > 0`` with MAX 0)
    disables it."""
    for conj in re.split(r"&&", cond):
        m = re.fullmatch(r"\s*\(?\s*(\w+)\s*(>|>=|!=)\s*(\w+)\s*\)?\s*", conj)
        if m and _const(code, m.group(1)) is not None and _const(code, m.group(3)) is not None:
            a, b = _const(code, m.group(1)), _const(code, m.group(3))
            if not {">": a > b, ">=": a >= b, "!=": a != b}[m.group(2)]:
                return False
    for m in re.finditer(r"(\+\+|--)?\s*\b(\w+)\b\s*(\+\+|--)?\s*(<=|<|>=|>|==|!=)\s*(\w+)", cond):
        var, rhs = m.group(2), m.group(5)
        if _const(code, var) is not None or _const(code, rhs) is None:
            continue
        stepped = m.group(1) or m.group(3) or re.search(
            rf"(\+\+|--)\s*\b{var}\b|\b{var}\s*(\+\+|--|\+=|-=)", region
        )
        if stepped:
            return True
    return False


def _persist_loops(code: str) -> list[tuple[bool, str]]:
    """``(unbounded, header)`` for each for/while loop whose body persists."""
    blanked = _blank_noise(code)
    bodies = dict(function_bodies(blanked))
    loops: list[tuple[bool, str]] = []
    for match in re.finditer(r"\b(for|while)\s*\(", blanked):
        close = _paren_end(blanked, match.end() - 1)
        header = blanked[match.end() : close]
        brace = re.match(r"\s*\{", blanked[close + 1 :])
        if not brace:
            continue
        open_brace = close + 1 + brace.end() - 1
        body = blanked[open_brace : _brace_end(blanked, open_brace) + 1]
        if not _reaches(body, bodies):
            continue
        cond = header.split(";")[1] if match.group(1) == "for" and header.count(";") == 2 else header
        bounded = _counter_bound(blanked, cond, header + body)
        for guard in re.finditer(r"\bif\s*\(", body):
            gclose = _paren_end(body, guard.end() - 1)
            after = body[gclose + 1 :]
            stmt = after[: _brace_end(after, after.index("{")) + 1] if after.lstrip().startswith("{") else after.split(";")[0]
            if re.search(r"\b(break|return)\b", stmt) and _counter_bound(
                blanked, body[guard.end() : gclose], body
            ):
                bounded = True
        loops.append((not bounded, " ".join(header.split())))
    return loops


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: Uses NVS (not raw flash_write)
    has_nvs = (
        "nvs_read" in stripped
        or "nvs_write" in stripped
        or "settings_load" in stripped
    )
    has_raw_flash = "flash_write" in stripped and "nvs" not in stripped.lower()
    details.append(
        CheckDetail(
            check_name="uses_nvs_not_raw_flash",
            passed=has_nvs and not has_raw_flash,
            expected="NVS API used (not raw flash_write) — NVS handles wear leveling",
            actual=(
                "NVS used"
                if has_nvs
                else "raw flash_write or no persistent storage"
            ),
            check_type="constraint",
        )
    )

    # Check 2: No k_malloc in main loop (memory leak prevention)
    # Find the main loop (while/for after main function)
    main_pos = max(
        stripped.find("int main("),
        stripped.find("void main("),
        stripped.find("int main(void"),
        stripped.find("void main(void"),
    )
    if main_pos != -1:
        main_body = stripped[main_pos:]
        loop_match = re.search(r'while\s*\(|for\s*\(', main_body)
        if loop_match:
            loop_body = main_body[loop_match.start():]
            has_malloc_in_loop = (
                "k_malloc" in loop_body or "malloc" in loop_body
            )
        else:
            has_malloc_in_loop = False
    else:
        has_malloc_in_loop = False
    details.append(
        CheckDetail(
            check_name="no_malloc_in_loop",
            passed=not has_malloc_in_loop,
            expected="No k_malloc/malloc in main loop (leak prevention for long-term operation)",
            actual=(
                "clean"
                if not has_malloc_in_loop
                else "malloc in loop — memory leak over time"
            ),
            check_type="constraint",
        )
    )

    # Check 3: Static/stack allocation for buffers
    has_static_buf = bool(
        re.search(r'static\s+(?:uint\w+|int\w*|char|struct)', stripped)
    ) or bool(
        re.search(
            r'(?:uint8_t|uint16_t|uint32_t|int)\s+\w+\s*(?:\[|;)', stripped
        )
    )
    details.append(
        CheckDetail(
            check_name="static_allocation",
            passed=has_static_buf,
            expected="Static or stack allocation for data buffers (no dynamic allocation)",
            actual=(
                "static/stack allocation found"
                if has_static_buf
                else "no static allocation detected"
            ),
            check_type="constraint",
        )
    )

    # Check 4: NVS full/error handling (ENOSPC or return value check)
    has_full_handling = bool(
        re.search(
            r'ENOSPC|NVS.*full|nvs_calc_free|no.*space',
            stripped,
            re.IGNORECASE,
        )
    ) or bool(
        re.search(r'ret\s*[<!=]+\s*0.*nvs|nvs.*ret\s*[<!=]+\s*0', stripped)
    )
    details.append(
        CheckDetail(
            check_name="nvs_full_handling",
            passed=has_full_handling,
            expected="NVS full/error condition handled (ENOSPC or return value check)",
            actual=(
                "error handling found"
                if has_full_handling
                else "no NVS error handling — will fail silently when full"
            ),
            check_type="constraint",
        )
    )

    # Check 5: Counter persisted across reboots
    has_persistent_counter = (
        ("nvs_read" in stripped or "settings_runtime_get" in stripped)
        and ("nvs_write" in stripped or "settings_runtime_set" in stripped)
        and bool(
            re.search(r'count|sample|index|sequence', stripped, re.IGNORECASE)
        )
    )
    details.append(
        CheckDetail(
            check_name="persistent_counter",
            passed=has_persistent_counter,
            expected="Sample counter read from and written to NVS (survives reboot)",
            actual=(
                "persistent counter found"
                if has_persistent_counter
                else "counter not persisted"
            ),
            check_type="constraint",
        )
    )

    # Check 6: Write rate not excessive (batching or rate-limiting)
    # For long-term operation, writing every cycle without rate consideration
    # wears flash. Check for sleep >= 1 second between writes, or batching logic.
    sleep_patterns = re.findall(r'K_SECONDS\s*\(\s*(\d+)\s*\)', stripped)
    sleep_patterns += [
        str(int(m) // 1000)
        for m in re.findall(r'K_MSEC\s*\(\s*(\d+)\s*\)', stripped)
        if int(m) >= 1000
    ]
    has_rate_limit = (
        any(int(s) >= 1 for s in sleep_patterns if s.isdigit())
        if sleep_patterns
        else False
    )
    # A named period driving an absolute deadline rate-limits writes exactly
    # like an inline K_MSEC(10000): `#define SAMPLE_PERIOD_MS 10000` +
    # `deadline += SAMPLE_PERIOD_MS; k_sleep(K_TIMEOUT_ABS_MS(deadline))`.
    # Requiring a literal rejected drift-free scheduling, the better pattern.
    timing_lines = "\n".join(
        line
        for line in stripped.splitlines()
        if re.search(r"sleep|deadline", line, re.IGNORECASE)
    )
    for name, value in re.findall(
        r"#define\s+(\w*(?:PERIOD|INTERVAL|DELAY)\w*)\s+(\d+)",
        stripped,
        re.IGNORECASE,
    ):
        threshold = 1000 if name.upper().endswith("_MS") else 1
        if int(value) >= threshold and re.search(rf"\b{re.escape(name)}\b", timing_lines):
            has_rate_limit = True
            break
    # Also accept batch/buffer patterns
    has_batch = bool(
        re.search(
            r'batch|buffer.*count|count.*threshold|BATCH_SIZE|WRITE_INTERVAL',
            stripped,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="write_rate_limited",
            passed=has_rate_limit or has_batch,
            expected="Write rate limited (>= 1s interval or batch buffering) for flash endurance",
            actual=(
                "rate-limited"
                if (has_rate_limit or has_batch)
                else "no rate limiting — excessive flash wear"
            ),
            check_type="constraint",
        )
    )

    # Check 7: Wrapping-safe counter type
    # For long-term: uint32_t counter wraps cleanly; signed int wraps with UB.
    has_unsigned_counter = bool(
        re.search(r'uint32_t\s+\w*count', stripped, re.IGNORECASE)
    ) or bool(
        re.search(r'uint64_t\s+\w*count', stripped, re.IGNORECASE)
    )
    details.append(
        CheckDetail(
            check_name="unsigned_counter_type",
            passed=has_unsigned_counter,
            expected="Counter uses uint32_t or uint64_t (not int — wraps correctly)",
            actual=(
                "unsigned type found"
                if has_unsigned_counter
                else "counter may be signed int — wrapping undefined behavior"
            ),
            check_type="constraint",
        )
    )

    # Check 8: The logging loop runs indefinitely ("operate reliably for
    # years"): a loop that persists samples must not stop after a fixed
    # number of cycles (a counter-bounded header, or a break/return guarded by
    # a counter limit). Loops that stop on errors only are not judged here.
    loops = _persist_loops(generated_code)
    runs_forever = not loops or any(unbounded for unbounded, _ in loops)
    details.append(
        CheckDetail(
            check_name="logging_loop_unbounded",
            passed=runs_forever,
            expected="Sampling/persist loop runs indefinitely (no fixed cycle limit)",
            actual=(
                "unbounded loop"
                if runs_forever
                else f"loop stops after a fixed count: {[h for _, h in loops]}"
            ),
            check_type="constraint",
        )
    )

    # Check 9: Cross-platform contamination
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL APIs",
            actual=(
                "clean"
                if not cross_plat
                else f"found: {[a for a, _ in cross_plat]}"
            ),
            check_type="constraint",
        )
    )

    return details
