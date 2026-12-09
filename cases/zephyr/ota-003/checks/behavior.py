"""Behavioral checks for DFU target flash write."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, check_return_after_error
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies, ordered_in_call_flow
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import blank_comments

import re

def _write_results_checked(code: str) -> bool:
    """Every dfu_target_write() call has its result tested."""
    c = _blank(code)
    sites = list(re.finditer(r"\bdfu_target_write\s*\(", c))
    if not sites:
        return False
    for m in sites:
        stmt_start = max(c.rfind(ch, 0, m.start()) for ch in ";{}") + 1
        prefix = c[stmt_start : m.start()]
        if re.search(r"\b(?:if|while|return)\b|\?|&&|\|\|", prefix):
            continue
        assign = re.search(r"(\w+)\s*[|+]?=\s*$", prefix)
        if not assign:
            return False
        var = re.escape(assign.group(1))
        rest = c[m.end() :]
        reassign = re.search(rf"\b{var}\s*=(?!=)", rest)
        window = rest[: reassign.start()] if reassign else rest
        if not re.search(rf"\b(?:if|while)\s*\([^;{{]*\b{var}\b", window):
            return False
    return True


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


_SUCCESS_DONE = re.compile(r"\bdfu_target_done\s*\(\s*(?!false\b|0\s*\))[^)]*\)")
_WRITE = re.compile(r"\bdfu_target_write\s*\(")


def _done_true_after_writes(code: str) -> bool:
    """dfu_target_done(true) (any non-false argument) runs after the last write.

    The first ``dfu_target_done`` in the file is usually the
    ``dfu_target_done(false)`` abort the prompt requires on init failure, so
    "first done after last write" rejected correct code. Decided per function
    (comments and strings ignored); when no function holds both a write and a
    success-done, fall back to helper-aware call flow.
    """
    has_success = False
    for _name, body in function_bodies(code):
        body = strip_string_literals(body)
        writes = [m.start() for m in _WRITE.finditer(body)]
        dones = [m.start() for m in _SUCCESS_DONE.finditer(body)]
        has_success = has_success or bool(dones)
        if writes and dones:
            return max(dones) > max(writes)
    return has_success and ordered_in_call_flow(
        code, ["dfu_target_write"], ["dfu_target_done"], second_anywhere_after=True
    )


_ABORT = re.compile(r"\bdfu_target_done\s*\(\s*(?:false|0)\s*\)")


def _balanced_end(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket matching ``text[pos] == open_ch``."""
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _statement_end(text: str, pos: int) -> int:
    """End of the statement (braced block or single statement) at ``pos``."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        return _balanced_end(text, pos, "{", "}")
    end = text.find(";", pos)
    return len(text) if end == -1 else end + 1


def _error_branch(text: str, call_pos: int) -> str:
    """The first ``if`` statement at/after a call, plus its ``else`` branch.

    Searching starts at the beginning of the call's statement, so
    ``if (api(...) < 0) {`` is found as well as ``ret = api(...); if (ret)``.
    """
    stmt_start = max(text.rfind(ch, 0, call_pos) for ch in ";{}") + 1
    m = re.compile(r"\bif\s*\(").search(text, stmt_start)
    if not m:
        return ""
    cond_end = _balanced_end(text, m.end() - 1, "(", ")")
    end = _statement_end(text, cond_end)
    tail = re.match(r"\s*else\b", text[end:])
    if tail:
        end = _statement_end(text, end + tail.end())
    return text[m.start():end]


def _reaches_abort(text: str, block: str, bodies: dict[str, str], depth: int) -> bool:
    """``block`` calls dfu_target_done(false), directly, via a helper, or a goto."""
    if _ABORT.search(block):
        return True
    for label in re.findall(r"\bgoto\s+(\w+)\s*;", block):
        lab = re.search(rf"^\s*{label}\s*:", text, re.MULTILINE)
        if lab and _ABORT.search(text[lab.end():lab.end() + 400]):
            return True
    if depth > 0:
        for name in re.findall(r"\b(\w+)\s*\(", block):
            if name in bodies and _reaches_abort(text, bodies[name], bodies, depth - 1):
                return True
    return False


def _failure_aborts(code: str, api: str, depth: int = 2) -> bool:
    """The error branch after the first call of ``api`` aborts the DFU.

    If ``api`` is wrapped in a helper whose own branch only propagates the
    error, the caller's branch for that helper is examined instead.
    """
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))
    for name, body in bodies.items():
        m = re.search(rf"\b{re.escape(api)}\s*\(", body)
        if not m:
            continue
        if _reaches_abort(text, _error_branch(body, m.start()), bodies, 2):
            return True
        if depth > 0 and name != "main" and name != api:
            return _failure_aborts(code, name, depth - 1)
        return False
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DFU target behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: init before write (mandatory ordering)
    # (LLM failure: calling dfu_target_write without prior init)
    init_pos = find_in_code(generated_code, "dfu_target_init")
    write_pos = find_in_code(generated_code, "dfu_target_write")
    details.append(
        CheckDetail(
            check_name="init_before_write",
            passed=init_pos != -1 and write_pos != -1 and init_pos < write_pos,
            expected="dfu_target_init() before dfu_target_write()",
            actual="correct order" if (init_pos != -1 and write_pos != -1 and init_pos < write_pos) else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: done() called after all writes
    # (LLM failure: omitting dfu_target_done entirely)
    done_ok = _done_true_after_writes(generated_code)
    details.append(
        CheckDetail(
            check_name="done_after_write",
            passed=done_ok,
            expected="dfu_target_done(true) called after all writes complete",
            actual="correct" if done_ok else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 3: Error path calls dfu_target_done(false) to abort
    # (LLM failure: leaving DFU in partially initialized state on error)
    has_abort = scoped_contains(generated_code, 'dfu_target_done(false)', scope='code_only')
    details.append(
        CheckDetail(
            check_name="abort_on_error",
            passed=has_abort,
            expected="dfu_target_done(false) called on error path to abort",
            actual="present" if has_abort else "missing (DFU left in bad state on error)",
            check_type="constraint",
        )
    )

    # Check 4: Error handling on init return value
    has_init_err = scoped_contains(generated_code, 'dfu_target_init', scope='code_only') and (
        scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="init_error_handling",
            passed=has_init_err,
            expected="Return value of dfu_target_init() checked",
            actual="present" if has_init_err else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Reboot called after done(true)
    done_true_pos = find_in_code(generated_code, "dfu_target_done(true)")
    reboot_pos = find_in_code(generated_code, "sys_reboot")
    details.append(
        CheckDetail(
            check_name="reboot_after_done",
            passed=done_true_pos != -1 and reboot_pos != -1 and reboot_pos > done_true_pos,
            expected="sys_reboot() called after dfu_target_done(true)",
            actual="correct" if (done_true_pos != -1 and reboot_pos != -1 and reboot_pos > done_true_pos) else "wrong or missing",
            check_type="constraint",
        )
    )

    # Check 6: Error handling on dfu_target_write return value
    # (LLM failure: ignoring write errors — partial flash writes go undetected)
    # Every dfu_target_write() result must be tested: the call sits in an
    # if/while/return/conditional expression, or its result variable is tested
    # in an if/while before that variable is assigned again. A "< 0" anywhere
    # in the file (e.g. on dfu_target_done(true)) is not enough.
    write_err_handled = _write_results_checked(generated_code)
    details.append(
        CheckDetail(
            check_name="write_error_handling",
            passed=write_err_handled,
            expected="Return value of dfu_target_write() checked (< 0 or != 0)",
            actual="present" if write_err_handled else "missing (write errors silently ignored)",
            check_type="constraint",
        )
    )

    # Check 7: No partial write to flash if error occurs (error path leads to abort, not continue)
    # (LLM failure: continuing to write chunks after a write error)
    # Note: "return" in generated_code is always true for any C code — use
    # check_return_after_error to verify that error-handling blocks contain returns.
    abort_returns = (
        scoped_contains(generated_code, 'dfu_target_done(false)', scope='code_only')
        and check_return_after_error(generated_code)
    )
    details.append(
        CheckDetail(
            check_name="abort_and_return_on_error",
            passed=abort_returns,
            expected="On error: dfu_target_done(false) called AND function returns (no partial write continues)",
            actual="correct" if abort_returns else "missing: may continue writing after error",
            check_type="constraint",
        )
    )

    # Check 8/9: "On any error: call dfu_target_done(false)". The branch that
    # handles a failed dfu_target_init() / dfu_target_write() must itself
    # abort; a dfu_target_done(false) somewhere else in the file is not enough.
    # (dfu_target_init leaves the target selected even when its init fails.)
    for api, name in (
        ("dfu_target_init", "init_failure_aborts"),
        ("dfu_target_write", "write_failure_aborts"),
    ):
        aborts = _failure_aborts(generated_code, api)
        details.append(
            CheckDetail(
                check_name=name,
                passed=aborts,
                expected=f"error branch after {api}() calls dfu_target_done(false)",
                actual="aborts" if aborts else f"{api}() failure path does not abort the DFU",
                check_type="constraint",
            )
        )

    # Check 10/11: the init and the final done(true) results are tested by an
    # if on THEIR result variable whose failure path leaves (a later if on the
    # write loop's ret does not count)
    for api, name, label in (
        ("dfu_target_init", "init_result_checked", "dfu_target_init()"),
        (r"dfu_target_done(?=\s*\(\s*(?:true|1)\s*\))", "done_true_result_checked", "dfu_target_done(true)"),
    ):
        ok = _result_checked(generated_code, api)
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=f"{label} result tested and the failure path returns",
                actual="checked" if ok else f"{label} result ignored",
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
