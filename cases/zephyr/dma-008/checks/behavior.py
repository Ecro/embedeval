"""Behavioral checks for DMA error handling with callback status check."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import strip_comments


_ERROR_FLAG_DECL = re.compile(
    r"(?P<qualifiers>(?:static\s+|volatile\s+)*)"
    r"(?P<type>atomic_t|_Atomic\s+\w+|(?:unsigned\s+|signed\s+)?"
    r"(?:int|long|short|char|bool|uint\d+_t|int\d+_t))\s+"
    r"(?P<name>\w*(?:error|err)\w*)\s*(?:=|;|\[)",
)


def _find_error_flag(code_only: str) -> "re.Match[str] | None":
    """Locate the declaration of the DMA error flag.

    Matches the *declaration* rather than any ``*err*`` token so the
    ``error_callback_dis`` field of ``struct dma_config`` is not mistaken for
    the flag, and covers both storage choices: ``volatile int dma_error``
    and ``atomic_t dma_error``.
    """
    return _ERROR_FLAG_DECL.search(code_only)


def _branch_after(code: str, start: int) -> str:
    """Return the branch body that begins at ``start``.

    Handles both ``{ ... }`` blocks and braceless single statements — a
    ``if (flag) return -EIO;`` guard is as much a return path as a braced one,
    and searching for the next ``{`` would wander into an unrelated block.
    """
    semicolon = code.find(";", start)
    open_brace = code.find("{", start)
    if open_brace == -1 or (semicolon != -1 and semicolon < open_brace):
        return code[start : semicolon + 1] if semicolon != -1 else code[start:]
    depth = 0
    for i in range(open_brace, len(code)):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if depth == 0:
                return code[open_brace : i + 1]
    return code[open_brace:]



# --- error-path helpers (2026-12 safety hardening) ---------------------------
_WAIT_APIS = (
    "k_sem_take",
    "k_event_wait",
    "k_event_wait_all",
    "k_poll",
    "k_condvar_wait",
    "k_msgq_get",
    "k_fifo_get",
    "k_queue_get",
)


def _blank_noise(code: str) -> str:
    """Comments and string-literal contents blanked; offsets preserved."""
    # one pass, so "//" inside a string literal is not read as a comment
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|/\*.*?\*/|//[^\n]*',
        lambda m: re.sub(r"[^\n]", " ", m.group(0)),
        code,
        flags=re.S,
    )


def _calls(text: str, api: str) -> list[tuple[int, int, list[str]]]:
    """(start, end-after-')', top-level args) of every call of ``api``."""
    out: list[tuple[int, int, list[str]]] = []
    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", text):
        depth, i, args, cur = 1, m.end(), [], ""
        while i < len(text) and depth:
            ch = text[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            if depth == 1 and ch == ",":
                args.append(cur.strip())
                cur = ""
            elif depth:
                cur += ch
            i += 1
        args.append(cur.strip())
        before = text[: m.start()].rstrip()
        prev = re.search(r"(\w+|\S)$", before)
        token = prev.group(1) if prev else ""
        # skip declarations / definitions (``int api(`` / ``*api(``)
        if token == "*" or (
            re.fullmatch(r"[A-Za-z_]\w*", token)
            and token not in ("return", "else", "do", "case")
        ):
            continue
        out.append((m.start(), i, args))
    return out


def _result_checked(text: str, start: int, end: int) -> bool:
    """True when the value returned by the call at ``start..end`` is used.

    Accepts a call inside a condition, an argument to another call or macro
    (``ESP_ERROR_CHECK``-style wrappers, ``__ASSERT``), ``return api(...)``,
    a comparison on the call itself, or assignment to a variable whose next
    use is a read (not an overwrite).
    """
    stmt = max(text.rfind(";", 0, start), text.rfind("{", 0, start),
               text.rfind("}", 0, start))
    prefix = text[stmt + 1 : start].strip()
    suffix_end = text.find(";", end)
    suffix = text[end : suffix_end if suffix_end != -1 else len(text)]
    if re.search(r"\(\s*void\s*\)\s*$", prefix):
        return False
    if re.match(r"(else\s+)?(if|while|switch|return)\b", prefix):
        return True
    if re.search(r"[!<>=]=|[<>?]|&&|\|\|", suffix):
        return True
    if prefix.endswith(("(", ",", "!", "?", ":")):
        return True
    m = re.search(r"([A-Za-z_][\w\.\->\[\]]*)\s*[-+|&]?=$", prefix)
    if not m:
        return False
    var = re.escape(re.split(r"[\.\[]|->", m.group(1))[0])
    full = re.escape(m.group(1))
    nxt = re.search(rf"\b{full}(?!\w)", text[suffix_end + 1 :] if suffix_end != -1 else "")
    if not nxt and full != var:
        nxt = re.search(rf"\b{var}\b", text[suffix_end + 1 :])
    if not nxt:
        return False
    rest = text[suffix_end + 1 + nxt.end() :]
    return not re.match(r"\s*=(?!=)", rest)


def _all_results_checked(code: str, apis: list[str]) -> tuple[bool, int]:
    """(every call site of any api checks its result, number of call sites)."""
    text = _blank_noise(code)
    sites = [s for api in apis for s in _calls(text, api)]
    return all(_result_checked(text, s, e) for s, e, _ in sites), len(sites)


def _bounded_waits(code: str) -> tuple[bool, bool]:
    """(no completion wait uses K_FOREVER, every timed wait's result is used)."""
    text = _blank_noise(code)
    bounded, checked = True, True
    for api in _WAIT_APIS:
        for s, e, args in _calls(text, api):
            timeout = args[-1] if args else ""
            if re.search(r"\bK_FOREVER\b", timeout):
                bounded = False
            elif not re.search(r"\bK_NO_WAIT\b", timeout):
                checked = checked and _result_checked(text, s, e)
    return bounded, checked


def _int_expr(code: str, expr: str) -> int | None:
    """Evaluate an integer expression after resolving ``#define`` macros."""
    defines = dict(re.findall(r"#define\s+(\w+)\s+([^\n]+)", code))
    for _ in range(5):
        expr = re.sub(
            r"\b[A-Za-z_]\w*\b",
            lambda m: f"({defines[m.group(0)]})" if m.group(0) in defines else m.group(0),
            expr,
        )
    expr = re.sub(r"(?<=\d)[uUlL]+\b", "", expr)
    if not re.fullmatch(r"[\d\s\(\)\+\-\*/%xXa-fA-F]*", expr) or re.search(r"[g-wyzG-WYZ]", expr):
        return None
    try:
        return int(eval(expr.replace("/", "//"), {"__builtins__": {}}))  # noqa: S307
    except Exception:
        return None


def _short_memcmp(code: str, minimum: int) -> list[str]:
    """memcmp/bcmp calls whose length resolves to a constant below ``minimum``."""
    text = _blank_noise(code)
    short = []
    for api in ("memcmp", "bcmp"):
        for _s, _e, args in _calls(text, api):
            if len(args) == 3 and "sizeof" not in args[2]:
                n = _int_expr(code, args[2])
                if n is not None and n < minimum:
                    short.append(args[2])
    return short


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA error handling behavioral properties and domain invariants."""
    details: list[CheckDetail] = []
    # Comment-free view: the checks below reason about declarations, call order
    # and branch bodies, none of which should be satisfiable from prose.
    code_only = strip_comments(generated_code)
    flag_decl = _find_error_flag(code_only)
    error_flag_name = flag_decl.group("name") if flag_decl else None
    flag_is_atomic = bool(flag_decl) and "atomic" in flag_decl.group("type")
    flag_is_volatile = bool(flag_decl) and "volatile" in flag_decl.group("qualifiers")

    # Check 1: Callback inspects the status parameter (status != 0 check)
    has_status_check = (
        scoped_contains(generated_code, 'status != 0', scope='code_only')
        or scoped_contains(generated_code, 'status < 0', scope='code_only')
        or scoped_contains(generated_code, 'if (status)', scope='code_only')
        or scoped_contains(generated_code, 'if(status)', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="callback_checks_status_parameter",
            passed=has_status_check,
            expected="DMA callback checks status parameter for non-zero (error) value",
            actual="present" if has_status_check else "missing status check in callback",
            check_type="constraint",
        )
    )

    # Check 2: the error flag itself must survive compiler optimisation and the
    # callback/thread race — `volatile` or `atomic_t` on the *flag* (not on some
    # buffer next to it). atomic_t is the stronger choice: volatile alone gives
    # no atomicity, so rejecting it punished the more correct answer.
    has_volatile_flag = flag_is_volatile or flag_is_atomic
    details.append(
        CheckDetail(
            check_name="error_flag_is_volatile",
            passed=has_volatile_flag,
            expected="Error flag declared volatile or atomic_t (not a plain int)",
            actual=(
                f"{flag_decl.group('type')} {error_flag_name}"
                if has_volatile_flag
                else "missing volatile/atomic on error flag — may be optimized away"
            ),
            check_type="constraint",
        )
    )

    # Check 3: dma_stop called on error (in callback or after)
    dma_stop_pos = find_in_code(generated_code, "dma_stop(")
    has_dma_stop = dma_stop_pos != -1
    details.append(
        CheckDetail(
            check_name="dma_stop_on_error",
            passed=has_dma_stop,
            expected="dma_stop() called when DMA error is detected",
            actual="present" if has_dma_stop else "missing — DMA channel not stopped on error",
            check_type="constraint",
        )
    )

    # Check 4: Error flag checked after semaphore wait in main
    # Use rfind to find the LAST usage of the error flag (the check in main, not the declaration)
    sem_pos = code_only.find("k_sem_take")
    if error_flag_name:
        # Last occurrence = the read in main (atomic_get(&flag) counts), not the
        # declaration.
        error_flag_last_pos = code_only.rfind(error_flag_name)
    else:
        error_flag_last_pos = -1
    error_checked_after_wait = (
        sem_pos != -1
        and error_flag_last_pos != -1
        and error_flag_last_pos > sem_pos
    )
    details.append(
        CheckDetail(
            check_name="error_flag_checked_after_wait",
            passed=error_checked_after_wait,
            expected="Error flag checked after semaphore wait (in main, not just in callback)",
            actual="correct order" if error_checked_after_wait else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 5: dma_stop present in code (error path guard)
    has_stop_near_error = has_dma_stop
    details.append(
        CheckDetail(
            check_name="dma_stop_in_error_path",
            passed=has_stop_near_error,
            expected="dma_stop() present in error-handling path",
            actual="present" if has_stop_near_error else "dma_stop missing from error path",
            check_type="constraint",
        )
    )

    # Check 6: Inside callback body, error flag is set when status != 0
    # LLM failure: checking status but not propagating it to the error flag
    callback_match = re.search(
        r'void\s+\w*(?:dma_callback|callback)\w*\s*\([^)]*(?:status)[^)]*\)\s*\{',
        generated_code, re.IGNORECASE
    )
    if not callback_match:
        # Broader fallback: any function with "callback" in name
        callback_match = re.search(
            r'void\s+\w*callback\w*\s*\([^{]*\)\s*\{',
            generated_code, re.IGNORECASE
        )
    if callback_match:
        cb_body_start = callback_match.end()
        cb_body = generated_code[cb_body_start:cb_body_start + 1000]
        status_check_match = re.search(r'if\s*\(\s*status|if\s*\(status', cb_body)
        if status_check_match:
            after_status_check = cb_body[status_check_match.start():status_check_match.start() + 200]
            # Recording the error can be an assignment or an atomic store —
            # `atomic_set(&dma_error, status)` propagates it exactly like
            # `dma_error = 1`, and requiring `=` failed the atomic form.
            flag_pattern = re.escape(error_flag_name) if error_flag_name else r"\w*(?:error|err)\w*"
            flag_set_in_error = bool(
                re.search(r'(?:dma_error\w*|error_flag|error_status)\s*=\s*(?!\s*0\b)', after_status_check)
            ) or bool(
                re.search(
                    rf"atomic_(?:set|or|add|inc)\s*\(\s*&?{flag_pattern}",
                    after_status_check,
                )
            )
            actual_cb_msg = (
                "error flag set within status check branch"
                if flag_set_in_error
                else "status checked but error flag NOT set in that branch"
            )
        else:
            flag_set_in_error = False
            actual_cb_msg = "no status check (if status) found in callback body"
    else:
        flag_set_in_error = False
        actual_cb_msg = "callback function with status parameter not found"
    details.append(
        CheckDetail(
            check_name="callback_sets_flag_on_error_status",
            passed=flag_set_in_error,
            expected="Inside callback: when status != 0, error flag is assigned (not just checked)",
            actual=actual_cb_msg,
            check_type="constraint",
        )
    )

    # Check 7 (new): Error flag check in main actually causes a return/abort.
    # LLM failure: reads the flag and prints a message but never returns on error,
    # allowing execution to proceed as if the DMA completed successfully.
    # Find error flag check in main — use the detected variable name
    # The guard may test the flag directly (`if (dma_error != 0)`) or a
    # local snapshot of it (`err = atomic_get(&dma_error); if (err != 0)`).
    # Either way the *branch body* must leave — a `return 0;` at the end of main
    # is not error handling.
    # On an error the callback never gives the semaphore, so the wait has
    # timed out: a flag branch that only prints and then falls into a guard on
    # the k_sem_take() result that returns (before the memcmp) still returns
    # an error right after printing "DMA error" — accepted.
    error_causes_return = False
    if error_flag_name:
        tail = code_only[sem_pos:] if sem_pos != -1 else code_only
        snapshots = set(
            re.findall(rf"(\w+)\s*=[^;]*\b{re.escape(error_flag_name)}\b", tail)
        )
        guarded_names = {error_flag_name} | snapshots
        wait_var = re.search(r"(\w+)\s*=\s*k_sem_take\s*\(", code_only)
        for guard in re.finditer(r"if\s*\(([^)]*)\)", tail):
            if not any(re.search(rf"\b{re.escape(n)}\b", guard.group(1)) for n in guarded_names):
                continue
            branch = _branch_after(tail, guard.end())
            if "return" in branch or "goto" in branch:
                error_causes_return = True
                break
            if wait_var:
                after = tail[guard.end() + len(branch):]
                verify = after.find("memcmp")
                if verify != -1:
                    after = after[:verify]
                name = re.escape(wait_var.group(1))
                for wait_guard in re.finditer(r"if\s*\(([^)]*)\)", after):
                    if not re.search(rf"\b{name}\b", wait_guard.group(1)):
                        continue
                    wait_branch = _branch_after(after, wait_guard.end())
                    if "return" in wait_branch or "goto" in wait_branch:
                        error_causes_return = True
                    break
            if error_causes_return:
                break
    details.append(
        CheckDetail(
            check_name="error_flag_causes_return",
            passed=error_causes_return,
            expected="Error flag check followed by a return (not just a log message)",
            actual="return present after error check" if error_causes_return else "error checked but no return — execution continues on error",
            check_type="constraint",
        )
    )

    # Check 8: Error flag read AFTER k_sem_take (not before synchronization)
    # LLM failure: reading error flag before waiting for DMA completion semaphore
    sem_take_pos = code_only.rfind("k_sem_take")
    # Reuse the already-detected error flag variable name
    error_flag_name_c7 = error_flag_name
    if error_flag_name_c7 and sem_take_pos != -1:
        # The flag must be read after the wait and that read must feed a branch.
        # Matching only `if (flag` missed `err = atomic_get(&flag); if (err)`.
        tail = code_only[sem_take_pos:]
        flag_read = tail.find(error_flag_name_c7)
        error_check_in_tail = flag_read != -1 and bool(
            re.search(r"if\s*\(", tail[flag_read:])
        )
        actual_order_msg = (
            "correct: error flag checked after k_sem_take"
            if error_check_in_tail
            else "error flag check not found after last k_sem_take (checked too early or missing)"
        )
    elif sem_take_pos == -1:
        error_check_in_tail = False
        actual_order_msg = "k_sem_take not found — cannot verify ordering"
    else:
        error_check_in_tail = False
        actual_order_msg = "error flag variable not identified — cannot verify ordering"
    details.append(
        CheckDetail(
            check_name="error_flag_read_after_sync",
            passed=error_check_in_tail,
            expected="Error flag checked (if dma_error) AFTER k_sem_take completes",
            actual=actual_order_msg,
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

    # Safety: device readiness is checked before use
    ready_ok, ready_n = _all_results_checked(generated_code, ["device_is_ready"])
    details.append(CheckDetail(
        check_name="device_ready_result_checked",
        passed=ready_ok and ready_n > 0,
        expected="device_is_ready() called and its result acted on",
        actual=f"{ready_n} call(s), checked={ready_ok}",
        check_type="constraint",
    ))
    # Safety: verification covers the whole 64-byte buffer
    short = _short_memcmp(generated_code, 64)
    details.append(CheckDetail(
        check_name="verify_covers_whole_buffer",
        passed=not short,
        expected="memcmp over all 64 transferred bytes",
        actual="ok" if not short else f"memcmp length {short}",
        check_type="constraint",
    ))

    return details
