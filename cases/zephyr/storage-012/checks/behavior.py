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

# --- result-checked / release-on-every-return helpers (safety-rule checks) ---
import re as _re

from embedeval.check_utils import _blank_code_noise, _brace_span, _call_sites

_FN_SIG = _re.compile(
    r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", _re.MULTILINE | _re.DOTALL
)
_LOG_CALL = _re.compile(r"\b(?:printk|printf|LOG_\w+|puts|fprintf)\s*\(")


def _fn_spans(c: str) -> list[tuple[str, int, int]]:
    """(name, open_brace, close_brace) of every function definition."""
    return [(m.group(1), m.end() - 1, _brace_span(c, m.end() - 1)) for m in _FN_SIG.finditer(c)]


def _enclosing_span(c: str, pos: int) -> tuple[int, int]:
    for _name, ob, cb in _fn_spans(c):
        if ob < pos < cb:
            return ob, cb
    return 0, len(c)


def _stmt_start(c: str, pos: int) -> int:
    i = pos - 1
    while i >= 0 and c[i] not in ";{}":
        i -= 1
    return i + 1


def _paren_end(c: str, open_paren: int) -> int:
    depth = 0
    for i in range(open_paren, len(c)):
        if c[i] == "(":
            depth += 1
        elif c[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(c)


_COND_PREFIX = _re.compile(r"\b(?:if|while|switch)\s*\(|^\s*return\b|\?")
_CMP_AFTER = _re.compile(r"^\s*(?:==|!=|<=|>=|<|>|&&|\|\||\?)")
_CMP_BEFORE = _re.compile(r"(?:==|!=|<=|>=|<|>|!|&&|\|\|)\s*$")


def _use_is_check(c: str, pos: int, end: int) -> bool:
    """Is the expression c[pos:end] tested (condition, comparison, return)?"""
    prefix = c[_stmt_start(c, pos) : pos]
    if _COND_PREFIX.search(prefix):
        return True
    return bool(_CMP_AFTER.match(c[end : end + 4]) or _CMP_BEFORE.search(prefix))


def unchecked_calls(code: str, api: str) -> list[str]:
    """Call sites of ``api`` whose result is never tested.

    Accepts ``if (api(...))``, ``if ((r = api(...)) < 0)``, ``return api(...)``,
    ``x = api(...);`` followed by a test of ``x`` (any name, logging in between
    allowed) and comparisons such as ``ok = api(...) == 0``. A result that is
    discarded, cast to void, or overwritten before it is tested is unchecked.
    """
    c = _blank_code_noise(code)
    bad: list[str] = []
    for site in _call_sites(c, api):
        end = _paren_end(c, c.index("(", site))
        if _use_is_check(c, site, end):
            continue
        prefix = c[_stmt_start(c, site) : site]
        m = _re.search(r"\b(\w+)\s*(?:\[[^\]]*\])?\s*=\s*(?:\(\s*\w+\s*\)\s*)?$", prefix)
        if not m:
            bad.append(f"{api}() result discarded")
            continue
        var = m.group(1)
        _ob, cb = _enclosing_span(c, site)
        checked = False
        for use in _re.finditer(rf"\b{_re.escape(var)}\b", c[end:cb]):
            upos = end + use.start()
            stmt = c[_stmt_start(c, upos) : upos]
            after = c[upos + len(var) : upos + len(var) + 3]
            if _re.match(r"\s*=[^=]", after) and not _COND_PREFIX.search(stmt):
                break  # overwritten before being tested
            if _use_is_check(c, upos, upos + len(var)):
                checked = True
                break
            if _LOG_CALL.search(stmt):
                continue  # only logged; keep looking for the test
            if _re.search(r"[|&+\-]=\s*$", stmt) or _re.search(r"\w+\s*\($", stmt.rstrip()):
                checked = True  # accumulated (err |= r) or handed to a helper
                break
        if not checked:
            bad.append(f"{api}() result stored in '{var}' but never tested")
    return bad


def _strip_nested(block: str) -> str:
    """Text of a block with every nested {...} removed (same-level statements)."""
    out, depth = [], 0
    for ch in block:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _if_body_span(c: str, if_pos: int) -> tuple[int, int]:
    cond_end = _paren_end(c, c.index("(", if_pos))
    i = cond_end
    while i < len(c) and c[i].isspace():
        i += 1
    if i < len(c) and c[i] == "{":
        return i, _brace_span(c, i)
    semi = c.find(";", i)
    return i, (len(c) if semi == -1 else semi)


def returns_without_release(code: str, acquire: str, release: str) -> list[str]:
    """Returns reached after ``acquire`` succeeded that skip ``release``.

    The function that acquires (or, when it hands the handle back without
    releasing, its caller) must release before every later return. The failure
    check right after the acquire is exempt. Release through a helper whose
    body calls ``release`` counts.
    """
    c = _blank_code_noise(code)
    fns = _fn_spans(c)

    def calls(body: str, names: set[str]) -> bool:
        return any(_call_sites(body, n) for n in names)

    releasers = {release} | {
        n for n, ob, cb in fns if calls(c[ob:cb], {release}) and not calls(c[ob:cb], {acquire})
    }
    owners = [(n, ob, cb) for n, ob, cb in fns if calls(c[ob:cb], {acquire})]
    lifted = []
    for n, ob, cb in owners:
        if calls(c[ob:cb], releasers):
            lifted.append((acquire, ob, cb))
        else:
            callers = [(n, ob2, cb2) for n2, ob2, cb2 in fns if n2 != n and calls(c[ob2:cb2], {n})]
            lifted += callers or [(acquire, ob, cb)]
    bad: list[str] = []
    for acq, ob, cb in lifted:
        sites = [s for s in _call_sites(c, acq) if ob < s < cb]
        if not sites:
            continue
        site = sites[0]
        end = _paren_end(c, c.index("(", site))
        prefix = c[_stmt_start(c, site) : site]
        cond = _re.search(r"\bif\s*\(", prefix)
        if cond:
            if_pos = _stmt_start(c, site) + cond.start()
        else:
            nxt = _re.compile(r"\bif\s*\(").search(c, end, cb)
            if_pos = nxt.start() if nxt else -1
        exempt = _if_body_span(c, if_pos) if if_pos >= 0 else (-1, -1)
        for r in _re.finditer(r"\breturn\b", c[end:cb]):
            rpos = end + r.start()
            if exempt[0] <= rpos <= exempt[1]:
                continue
            depth, i = 0, rpos - 1
            while i > ob:
                if c[i] == "}":
                    depth += 1
                elif c[i] == "{":
                    if depth == 0:
                        break
                    depth -= 1
                i -= 1
            same_level = _strip_nested(c[i + 1 : rpos])
            if not calls(same_level, releasers):
                line = c.count("\n", 0, rpos) + 1
                bad.append(f"return at line {line} skips {release}()")
    return bad
# --- end safety-rule helpers ---


_SLEEP_CALL = _re.compile(r"\bk_(?:sleep|msleep|usleep|yield)\s*\(|\bk_timer_status_sync\s*\(")


def _logger_aborts_on_error(code: str) -> list[str]:
    """``return`` or error-driven ``break`` inside the periodic logging loop.

    The loop that sleeps between samples is the logger; leaving it when a
    write fails (ENOSPC included) stops logging for good.
    """
    from embedeval.check_utils import _loop_body_spans

    c = _blank_code_noise(code)
    spans = _loop_body_spans(c)
    # Only a loop that persists (directly or through helpers) is the logger;
    # a sleeping mount-retry loop that returns once nvs_mount() succeeds is not.
    bodies = dict(function_bodies(_blank_noise(code)))
    bad: list[str] = []
    for s, e in spans:
        body = c[s:e]
        if not _SLEEP_CALL.search(body) or not _reaches(body, bodies):
            continue
        for m in _re.finditer(r"\breturn\b", body):
            bad.append(f"return inside the logging loop (line {c.count(chr(10), 0, s + m.start()) + 1})")
        for m in _re.finditer(r"\bbreak\s*;", body):
            p = s + m.start()
            inner = [sp for sp in spans if sp[0] < p < sp[1] and sp != (s, e) and s <= sp[0]]
            if inner or _re.search(r"\bswitch\s*\(", c[s:p]):
                continue  # leaves a nested retry loop or a switch, not the logger
            stmt = c[_stmt_start(c, p) : p]
            if_m = None
            for if_m in _re.finditer(r"\bif\s*\(", c[s:p]):
                pass
            cond = ""
            if if_m is not None:
                ip = s + if_m.start()
                bs, be = _if_body_span(c, ip)
                if bs <= p <= be:
                    cond = c[ip : _paren_end(c, c.index("(", ip))]
            if _re.search(r"<\s*0\b|ENOSPC|!=\s*0\b", cond + stmt):
                bad.append("break on a write error leaves the logging loop")
    return bad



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
    # The counter need not be named *count*: a record's `seq` advanced with
    # `.seq = latest.seq + 1U` is the same thing. Any variable or field the
    # code steps by one outside a for-header counts when it is declared
    # uint32_t/uint64_t; for-loop indices do not.
    no_for_headers = re.sub(r"\bfor\s*\([^)]*\)", " ", stripped)
    stepped = set(
        re.findall(r"(?:\+\+\s*|\b)(\w+)\s*\+\+", no_for_headers)
        + re.findall(r"\+\+\s*(?:\w+\s*(?:\.|->)\s*)*(\w+)", no_for_headers)
        + re.findall(r"\b(\w+)\s*\+=\s*1[uUlL]*\b", no_for_headers)
        + [
            m.group(1)
            for m in re.finditer(
                r"(?:\.|\b)(\w+)\s*=\s*(?:\w+\s*(?:\.|->)\s*)*(\w+)\s*\+\s*1[uUlL]*\b",
                no_for_headers,
            )
            if m.group(1) == m.group(2)
        ]
    )
    has_unsigned_counter = bool(
        re.search(r'uint32_t\s+\w*count', stripped, re.IGNORECASE)
    ) or bool(
        re.search(r'uint64_t\s+\w*count', stripped, re.IGNORECASE)
    ) or any(
        re.search(rf"\buint(?:32|64)_t\s+{re.escape(name)}\s*[;=,\[)]", stripped)
        for name in stepped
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

    # Safety rules: storage must be mounted before use, and a full store
    # (or any write error) must not end the logger (requirement 5).
    unchecked = unchecked_calls(generated_code, "nvs_mount")
    details.append(
        CheckDetail(
            check_name="mount_result_checked",
            passed=not unchecked,
            expected="nvs_mount() result tested before the store is used",
            actual="ok" if not unchecked else "; ".join(unchecked[:3]),
            check_type="constraint",
        )
    )
    aborts = _logger_aborts_on_error(generated_code)
    details.append(
        CheckDetail(
            check_name="write_error_does_not_stop_logger",
            passed=not aborts,
            expected="a failed write (ENOSPC included) is handled inside the loop; logging continues",
            actual="ok" if not aborts else "; ".join(aborts[:3]),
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
