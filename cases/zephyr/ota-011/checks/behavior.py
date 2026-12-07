"""Behavioral checks for ota-011 (confirm the new image only if self_test passes)."""

import re

from embedeval.check_utils import function_bodies, strip_comments, strip_string_literals
from embedeval.models import CheckDetail

_CONFIRM_APIS = ("boot_write_img_confirmed", "boot_write_img_confirmed_multi")

# Normalised self_test conditions (``X`` = the self_test() result).
_SUCCESS_CONDS = {"X==0", "0==X", "!X", "X>=0", "0<=X"}
_FAILURE_CONDS = {"X!=0", "0!=X", "X", "X<0", "0>X"}


def _balanced(code: str, start: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket matching ``code[start]`` (== open_ch)."""
    depth = 0
    for i in range(start, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return len(code)


def _statement_end(code: str, start: int) -> int:
    """End of the statement starting at ``start`` (a {block} or up to ``;``)."""
    while start < len(code) and code[start].isspace():
        start += 1
    if start < len(code) and code[start] == "{":
        return _balanced(code, start, "{", "}")
    end = code.find(";", start)
    return len(code) if end == -1 else end + 1


def _confirm_guarded_by_self_test(code: str) -> bool:
    """True when the confirm call runs only on the self_test() success path.

    Accepts ``if (self_test() == 0) { confirm }``, ``rc = self_test();
    if (rc == 0) ...``, ``if (!self_test())``, and the early-return shape
    ``if (self_test() != 0) { ...; return; } confirm``. A confirm reached
    through a helper (``confirm_image()``) counts as a confirm.
    """
    code = strip_string_literals(strip_comments(code))
    confirm_names = set(_CONFIRM_APIS)
    for name, body in function_bodies(code):
        if name != "main" and any(re.search(rf"\b{a}\s*\(", body) for a in _CONFIRM_APIS):
            confirm_names.add(name)
    confirm_re = re.compile(rf"\b(?:{'|'.join(map(re.escape, confirm_names))})\s*\(")
    result_vars = set(re.findall(r"\b(\w+)\s*=\s*self_test\s*\(", code))

    for m in re.finditer(r"\bif\s*\(", code):
        cond_end = _balanced(code, m.end() - 1, "(", ")")
        cond = re.sub(r"\s+", "", code[m.end() : cond_end - 1])
        cond = re.sub(r"self_test\(\)", "X", cond)
        for var in result_vars:
            cond = re.sub(rf"\b{re.escape(var)}\b", "X", cond)
        cond = re.sub(r"\(\w+=X\)|\w+=X", "X", cond)
        while cond.startswith("(") and cond.endswith(")") and "X" in cond:
            cond = cond[1:-1]
        if cond not in _SUCCESS_CONDS | _FAILURE_CONDS:
            continue

        then_end = _statement_end(code, cond_end)
        then_block = code[cond_end:then_end]
        else_m = re.match(r"\s*else\b", code[then_end:])
        else_end = _statement_end(code, then_end + else_m.end()) if else_m else then_end
        else_block = code[then_end:else_end] if else_m else ""

        if cond in _SUCCESS_CONDS:
            if confirm_re.search(then_block) and not confirm_re.search(else_block):
                return True
        else:
            if confirm_re.search(then_block):
                continue
            if confirm_re.search(else_block):
                return True
            # Early-return failure branch, confirm afterwards in the same function.
            if re.search(r"\breturn\b", then_block):
                func_end = next(
                    (
                        _balanced(code, b.start(), "{", "}")
                        for b in re.finditer(r"\{", code[:cond_end])
                        if _balanced(code, b.start(), "{", "}") > then_end
                    ),
                    len(code),
                )
                if confirm_re.search(code[else_end:func_end]):
                    return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # The confirm call sits on the self_test() success path only: inside a
    # success branch, in the else of a failure branch, or after a failure
    # branch that returns. Any comparison spelling / result variable counts.
    has_rollback_branch = _confirm_guarded_by_self_test(generated_code)
    details.append(
        CheckDetail(
            check_name="self_test_failure_branch",
            passed=has_rollback_branch,
            expected="Branch on self_test() result so failure path skips confirm",
            actual="branch present"
            if has_rollback_branch
            else "no failure branch — confirm always runs",
            check_type="constraint",
        )
    )

    # Rollback-related output keyword present (any of)
    has_rollback_msg = "rollback" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="rollback_reported",
            passed=has_rollback_msg,
            expected="Rollback path prints a status message (e.g. 'rollback pending')",
            actual="present" if has_rollback_msg else "missing",
            check_type="constraint",
        )
    )

    return details
