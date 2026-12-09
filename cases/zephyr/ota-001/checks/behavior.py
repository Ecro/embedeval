"""Behavioral checks for OTA image confirmation."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies

import re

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


def _reaching(b: str, api: str, depth: int = 3) -> set[str]:
    """Names whose call reaches ``api``: the API itself plus helpers that call it."""
    bodies = dict(function_bodies(b))
    names = {api}
    for _ in range(depth):
        new = {n for n, body in bodies.items()
               if n not in names and any(re.search(rf"\b{x}\s*\(", body) for x in names)}
        if not new:
            break
        names |= new
    return names


def _reached_in(text: str, names: set[str]) -> bool:
    return any(re.search(rf"\b{n}\s*\(", text) for n in names)


def _then_else(b: str, close: int) -> tuple[tuple[int, int], tuple[int, int] | None]:
    t0, t1 = _stmt_span(b, close + 1)
    e = re.match(r"\s*else\b", b[t1:])
    if e:
        return (t0, t1), _stmt_span(b, t1 + e.end())
    return (t0, t1), None


def _confirm_only_when_unconfirmed(code: str, check_api: str, confirm_api: str) -> bool:
    """Every if that tests ``check_api`` keeps ``confirm_api`` on its not-confirmed side."""
    b = _blank(code)
    reach = _reaching(b, confirm_api)
    reach.discard(check_api)
    vars_ = {re.escape(m.group(1)) for m in re.finditer(
        rf"([\w.>\[\]-]+)\s*=\s*(?:\([^)]*\)\s*)?{check_api}\s*\(", b)}
    subj = rf"(?:{check_api}\s*\([^()]*\)" + "".join(rf"|(?<![\w.>]){v}\b" for v in vars_) + ")"
    for m in re.finditer(r"\bif\s*\(", b):
        close = _match_close(b, m.end() - 1, "(", ")")
        cond = b[m.end():close]
        if not re.search(subj, cond) or re.search(r"<\s*0|>=\s*0", cond):
            continue
        negated = bool(
            re.search(rf"!\s*\(?\s*{subj}", cond)
            or re.search(rf"{subj}\s*==\s*(?:0|false)\b", cond)
            or re.search(rf"\b(?:0|false)\s*==\s*{subj}", cond)
        )
        (t0, t1), els = _then_else(b, close)
        in_then = _reached_in(b[t0:t1], reach)
        if negated and not in_then and els and _reached_in(b[els[0]:els[1]], reach):
            return False
        if not negated and in_then:
            return False
    return True


def _block_tail_leaves(b: str, pos: int) -> bool:
    """A return/goto follows ``pos`` before its enclosing block closes."""
    depth = 0
    for m in re.finditer(r"[{}]|\b(?:return|goto)\b", b[pos:]):
        t = m.group(0)
        if t == "{":
            depth += 1
        elif t == "}":
            depth -= 1
            if depth < 0:
                return False
        elif depth == 0:
            return True
    return False


def _failure_branch_leaves(code: str, func: str) -> bool:
    """The failure side of every test of ``func``'s result returns/gotos.

    ``func`` returns 0 on success (or true on success when declared bool).
    Accepts ``if (rc != 0) { ...; return }``, ``if (f() == 0) { ok } else
    { ...; return }`` and an if without else followed by a return.
    """
    b = _blank(code)
    is_bool = bool(re.search(rf"\bbool\s+{func}\s*\(", b))
    sites = [m for m in re.finditer(rf"\b{func}\s*\(", b)
             if not re.search(r"\b(?:int|bool|void|static|int32_t|uint8_t|inline)\s*\**\s*$", b[:m.start()])]
    if not sites:
        return True

    def judge(close: int, cond: str, subj: str) -> bool:
        success_then = bool(
            re.search(rf"{subj}\s*==\s*(?:0|false)\b", cond)
            or re.search(rf"\b(?:0|false)\s*==\s*{subj}", cond)
            or re.search(rf"!\s*\(?\s*{subj}", cond)
        )
        if is_bool:
            success_then = not success_then
        (t0, t1), els = _then_else(b, close)
        if not success_then:
            return bool(re.search(r"\b(?:return|goto)\b", b[t0:t1]))
        if els:
            return bool(re.search(r"\b(?:return|goto)\b", b[els[0]:els[1]]))
        return _block_tail_leaves(b, t1)

    for c in sites:
        start = max(b.rfind(";", 0, c.start()), b.rfind("{", 0, c.start()), b.rfind("}", 0, c.start())) + 1
        prefix = b[start:c.start()]
        if re.search(r"\breturn\b", prefix):
            continue
        ifm = list(re.finditer(r"\bif\s*\(", prefix))
        if ifm:
            open_p = start + ifm[-1].end() - 1
            close = _match_close(b, open_p, "(", ")")
            if not judge(close, b[open_p:close + 1], rf"{func}\s*\([^()]*\)"):
                return False
            continue
        v = re.search(r"([\w.>\[\]-]+)\s*=\s*(?:\([^)]*\)\s*)?$", prefix)
        if not v:
            return False
        var = re.escape(v.group(1))
        call_end = _match_close(b, c.end() - 1, "(", ")")
        ok = False
        for m in re.finditer(r"\bif\s*\(", b[call_end:]):
            open_p = call_end + m.end() - 1
            close = _match_close(b, open_p, "(", ")")
            cond = b[open_p:close + 1]
            if re.search(rf"(?<![\w.>]){var}\b", cond):
                ok = judge(close, cond, rf"(?<![\w.>]){var}\b")
                break
        if not ok:
            return False
    return True


def _self_test_name(code: str) -> str | None:
    b = _blank(code)
    for name in ("self_test", "selftest", "run_self_test", "app_validate", "validate_firmware"):
        if re.search(rf"\b{name}\s*\(", b):
            return name
    return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate OTA behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Check confirmed BEFORE writing confirm
    # (LLM failure: unconditionally confirming without checking)
    check_pos = find_in_code(generated_code, "boot_is_img_confirmed")
    write_pos = find_in_code(generated_code, "boot_write_img_confirmed")
    details.append(
        CheckDetail(
            check_name="check_before_confirm",
            passed=check_pos != -1 and write_pos != -1 and check_pos < write_pos,
            expected="boot_is_img_confirmed() before boot_write_img_confirmed()",
            actual="correct order" if (check_pos != -1 and write_pos != -1 and check_pos < write_pos) else "wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Self-test BEFORE boot_write_img_confirmed (ordering enforced)
    # (LLM failure: confirming image without any self-test, or self-test after confirm)
    # Look for explicit self_test function definition/call, or validate/check call before confirm
    self_test_patterns = ["self_test()", "selftest()", "run_self_test", "app_validate", "validate_firmware"]
    self_test_pos = -1
    for p in self_test_patterns:
        pos = find_in_code(generated_code, p)
        if pos != -1:
            self_test_pos = pos
            break
    confirm_pos = find_in_code(generated_code, "boot_write_img_confirmed")
    test_before_confirm = (
        self_test_pos != -1
        and confirm_pos != -1
        and self_test_pos < confirm_pos
    )
    details.append(
        CheckDetail(
            check_name="self_test_before_confirm",
            passed=test_before_confirm,
            expected="self_test() (or equivalent) called BEFORE boot_write_img_confirmed()",
            actual="correct order" if test_before_confirm else "missing self-test or wrong order (confirming before testing!)",
            check_type="constraint",
        )
    )

    # Check 3: Rollback path exists (non-confirmation on failure)
    # (LLM failure: always confirming, no rollback possible)
    has_conditional = (
        scoped_contains(generated_code, 'if', scope='code_only')
        and scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="conditional_confirmation",
            passed=has_conditional,
            expected="Conditional confirmation (not unconditional)",
            actual="conditional" if has_conditional else "unconditional",
            check_type="constraint",
        )
    )

    # Check 4: Error handling for boot_write_img_confirmed return value
    # (LLM failure: ignoring return value — silent confirm failure)
    # Accept < 0, != 0, or == 0 only when paired with else (error branch)
    has_err_pattern = scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    has_success_with_else = scoped_contains(generated_code, '== 0', scope='code_only') and scoped_contains(generated_code, 'else', scope='code_only')
    write_ret_handled = (
        scoped_contains(generated_code, 'boot_write_img_confirmed', scope='code_only')
        and (has_err_pattern or has_success_with_else)
    )
    details.append(
        CheckDetail(
            check_name="confirm_error_handling",
            passed=write_ret_handled,
            expected="Return value of boot_write_img_confirmed() checked (< 0 or != 0)",
            actual="present" if write_ret_handled else "missing (confirm failure silently ignored)",
            check_type="constraint",
        )
    )

    # Check 5: boot_write_img_confirmed NOT called unconditionally at top-level
    # (LLM failure: always confirming every boot without checking if image is unconfirmed)
    # The confirm must be inside an if block that guards it
    has_guard = scoped_contains(generated_code, 'if', scope='code_only') and scoped_contains(generated_code, 'boot_is_img_confirmed', scope='code_only')
    details.append(
        CheckDetail(
            check_name="confirm_guarded_by_check",
            passed=has_guard,
            expected="boot_write_img_confirmed() only called inside conditional block guarded by boot_is_img_confirmed()",
            actual="guarded" if has_guard else "called unconditionally on every boot (dangerous!)",
            check_type="constraint",
        )
    )

    # Check 6: a failing self-test leaves main (no confirm, no normal run)
    st = _self_test_name(generated_code)
    st_gates = st is None or _failure_branch_leaves(generated_code, st)
    details.append(
        CheckDetail(
            check_name="self_test_failure_returns",
            passed=st_gates,
            expected="self_test() result tested; the failure path returns before boot_write_img_confirmed()",
            actual="gated" if st_gates else "self-test failure does not stop confirmation / return",
            check_type="constraint",
        )
    )

    # Check 7: confirmation happens on the NOT-confirmed side of the check
    side_ok = _confirm_only_when_unconfirmed(
        generated_code, "boot_is_img_confirmed", "boot_write_img_confirmed"
    )
    details.append(
        CheckDetail(
            check_name="confirm_on_unconfirmed_branch",
            passed=side_ok,
            expected="boot_write_img_confirmed() reached only when boot_is_img_confirmed() is false",
            actual="correct branch" if side_ok else "confirmation runs when the image is already confirmed (condition inverted)",
            check_type="constraint",
        )
    )

    # Check 8: the boot_write_img_confirmed() result is actually tested
    confirm_tested = _result_checked(generated_code, "boot_write_img_confirmed", need_exit=False)
    details.append(
        CheckDetail(
            check_name="confirm_result_tested",
            passed=confirm_tested,
            expected="boot_write_img_confirmed() return value tested",
            actual="tested" if confirm_tested else "boot_write_img_confirmed() result ignored",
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
