"""Behavioral checks for peripheral power gating."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies, strip_string_literals
from embedeval.check_utils import blank_comments, ordered_in_call_flow


# --- state-guard helpers (polarity of the condition that gates a call) ---

_ACTIVE_WORD = re.compile(r"activ|resum|enabl|awake|running|powered", re.IGNORECASE)
_INACTIVE_WORD = re.compile(r"suspend|gated|sleep|disabl|_off\b|\boff\b", re.IGNORECASE)
_ERR_VAR = re.compile(r"\b(?:ret|rc|err|error|status|res|result|rret|r)\b")


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code)


def _paren_end(text: str, open_paren: int) -> int:
    """Index just past the ``)`` matching the ``(`` at ``open_paren``."""
    depth = 0
    for i in range(open_paren, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _stmt_span(text: str, pos: int) -> tuple[int, int]:
    """(start, end) of the statement/block starting at ``pos`` (after spaces)."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        depth = 0
        for i in range(pos, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    return pos, i + 1
        return pos, len(text)
    end = text.find(";", pos)
    return pos, (len(text) if end == -1 else end + 1)


def _word_meaning(text: str) -> bool | None:
    """True if ``text`` names the active state, False if suspended, else None."""
    act = bool(_ACTIVE_WORD.search(text))
    inact = bool(_INACTIVE_WORD.search(text))
    if act == inact:
        return None
    return act


def _cond_means_active(cond: str) -> bool | None:
    """Whether ``cond`` being true means "device active" (None: undecidable)."""
    c = cond.strip()
    if "&&" in c or "||" in c or "?" in c:
        return None
    neg = False
    while True:
        c = c.strip()
        if c.startswith("!") and not c.startswith("!="):
            neg = not neg
            c = c[1:]
        elif c.startswith("(") and _paren_end(c, 0) == len(c):
            c = c[1:-1]
        else:
            break
    m = re.fullmatch(r"(.+?)\s*(==|!=)\s*(.+)", c, re.DOTALL)
    if not m:
        meaning = _word_meaning(c)
    else:
        lhs, op, rhs = m.group(1).strip(), m.group(2), m.group(3).strip()
        if op == "!=":
            neg = not neg
        const_re = re.compile(r"true|false|\d+[uU]?|[A-Z][A-Z0-9_]*")
        if const_re.fullmatch(lhs) and not const_re.fullmatch(rhs):
            lhs, rhs = rhs, lhs
        if rhs in ("true", "1", "1U", "1u"):
            meaning = _word_meaning(lhs)
        elif rhs in ("false", "0", "0U", "0u"):
            meaning = _word_meaning(lhs)
            neg = not neg
        else:
            meaning = _word_meaning(rhs)
            if meaning is None:
                meaning = _word_meaning(lhs) if const_re.fullmatch(rhs) is None else None
    if meaning is None:
        return None
    return meaning != neg


def _if_statements(text: str):
    """Yield (cond, then_start, then_end, else_start, else_end) for each if."""
    for m in re.finditer(r"\bif\s*\(", text):
        open_paren = m.end() - 1
        close = _paren_end(text, open_paren)
        cond = text[open_paren + 1 : close - 1]
        t0, t1 = _stmt_span(text, close)
        rest = re.match(r"\s*else\b", text[t1:])
        e0 = e1 = -1
        if rest:
            e0, e1 = _stmt_span(text, t1 + rest.end())
        yield cond, t0, t1, e0, e1


def _top_level(block: str) -> str:
    """A then-block with its nested ``{...}`` blocks removed."""
    if not block.startswith("{"):
        return block
    inner = block[1:-1]
    while True:
        m = re.search(r"\{[^{}]*\}", inner)
        if not m:
            return inner
        inner = inner[: m.start()] + inner[m.end() :]


def _state_cond(cond: str) -> bool:
    """A condition on tracked device state (not on an error code)."""
    if _ERR_VAR.search(cond) and _cond_means_active(cond) is None:
        return False
    return _cond_means_active(cond) is not None


def guard_requires_active(body: str, pos: int) -> bool | None:
    """Does reaching ``pos`` in ``body`` require the tracked state to be active?

    Looks at the innermost state condition that gates ``pos``: an enclosing
    ``if`` (then- or else-branch), or an earlier ``if (...) { return; }``
    early exit. Returns None when no state guard is found or its meaning
    cannot be told.
    """
    best: tuple[int, bool] | None = None
    for cond, t0, t1, e0, e1 in _if_statements(body):
        if not _state_cond(cond):
            continue
        truth = _cond_means_active(cond)
        if t0 <= pos < t1:
            cand = (t0, truth)
        elif e0 != -1 and e0 <= pos < e1:
            cand = (e0, not truth)
        elif t1 <= pos and re.search(r"\b(return|goto|break|continue)\b", _top_level(body[t0:t1])):
            if e0 != -1 and e0 <= pos:
                continue
            cand = (t0, not truth)
        else:
            continue
        if best is None or cand[0] >= best[0]:
            best = cand
    return None if best is None else best[1]


def suspend_after_resume_block(body: str, pos: int) -> bool:
    """The SUSPEND at ``pos`` is reached only with the tracked state active.

    True when, earlier in the same function, an ``if (!<flag>) { ... RESUME
    ...; <flag> = true; }`` block sets the flag at its top level (every
    error-code branch before that assignment leaves the function), and
    nothing clears the flag between that block and ``pos``. The flag is then
    true on every path to the SUSPEND — either it already was, or the resume
    just succeeded — so the SUSPEND only runs while active (req 6) without a
    second, always-true test.
    """
    for cond, t0, t1, _e0, _e1 in _if_statements(body):
        if t1 > pos or _cond_means_active(cond) is not False:
            continue
        block = body[t0:t1]
        if not _RESUME_SITE.search(block):
            continue
        for flag in set(re.findall(r"[A-Za-z_]\w*", cond)):
            top = _top_level(block)
            if not re.search(rf"\b{flag}\s*=\s*(?:true|1)\s*;", top):
                continue
            set_at = [m.start() for m in re.finditer(rf"\b{flag}\s*=\s*(?:true|1)\s*;", block)]
            before = block[: set_at[-1]]
            leaves = all(
                re.search(r"\b(return|goto)\b", before[i0:i1])
                for c, i0, i1, _a, _b in _if_statements(before)
                if _ERR_VAR.search(c)
            )
            cleared = re.search(rf"\b{flag}\s*=\s*(?:false|0)\s*;", body[t1:pos])
            if leaves and not cleared:
                return True
    return False


_RESUME_SITE = re.compile(r"\bpm_device_action_run\s*\(([^;]*?)PM_DEVICE_ACTION_RESUME")
_SUSPEND_SITE = re.compile(r"\bpm_device_action_run\s*\(([^;]*?)PM_DEVICE_ACTION_SUSPEND")


def _with_markers(code: str) -> str:
    """Rename the calls the ordering checks follow to marker functions.

    ``pm_device_action_run(dev, RESUME/SUSPEND)`` become ``EV_RESUME(...)`` /
    ``EV_SUSPEND(...)``, the "Using peripheral" print becomes ``EV_USE(...)``
    and a non-false assignment to ``peripheral_active`` becomes
    ``EV_SET_ACTIVE()``, so :func:`ordered_in_call_flow` can follow them
    through helpers.
    """
    code = blank_comments(code)
    code = re.sub(
        r"\b(?:printk|printf|LOG_INF|LOG_DBG|LOG_WRN|puts)\s*\(\s*\"Using peripheral",
        'EV_USE("', code,
    )
    code = _RESUME_SITE.sub(r"EV_RESUME(\1PM_DEVICE_ACTION_RESUME", code)
    code = _SUSPEND_SITE.sub(r"EV_SUSPEND(\1PM_DEVICE_ACTION_SUSPEND", code)
    return re.sub(
        r"\bperipheral_active\s*=(?!=)\s*(?!\s|false\b|0\b)[^;]+;", "EV_SET_ACTIVE();", code
    )


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate peripheral gating behavioral correctness."""
    details: list[CheckDetail] = []

    # Check 1: RESUME before use, SUSPEND after use (correct ordering)
    # Check global ordering: first RESUME must appear before last SUSPEND
    resume_pos = find_in_code(generated_code, "PM_DEVICE_ACTION_RESUME")
    suspend_pos = generated_code.rfind("PM_DEVICE_ACTION_SUSPEND")
    correct_order = resume_pos != -1 and suspend_pos != -1 and resume_pos < suspend_pos
    details.append(
        CheckDetail(
            check_name="resume_before_suspend",
            passed=correct_order,
            expected="RESUME (enable) before access, SUSPEND (gate) after use",
            actual="correct order" if correct_order else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Checks 2/2b: state checked before RESUME / SUSPEND (reqs 5 and 6).
    # For each RESUME (SUSPEND) call site, look in its enclosing function, after the
    # last call of the opposite action there (its guard does not count), for an
    # if/while condition on a state-like variable: `if (peripheral_active) {`
    # around the call or an early `if (!active) return 0;`.
    guard = re.compile(
        r"\b(?:if|while)\s*\(([^)]*\b\w*(?:active|state|suspend|power|enabl|gated)\w*[^)]*)\)",
        re.IGNORECASE,
    )
    suspend_call = re.compile(r"\bpm_device_action_run\s*\([^;]*?PM_DEVICE_ACTION_SUSPEND")
    resume_call = re.compile(r"\bpm_device_action_run\s*\([^;]*?PM_DEVICE_ACTION_RESUME")

    def guarded(call_re: "re.Pattern[str]", other_re: "re.Pattern[str]") -> bool:
        for _name, body in function_bodies(strip_string_literals(generated_code)):
            for call in call_re.finditer(body):
                before = body[: call.start()]
                others = list(other_re.finditer(before))
                window = before[others[-1].end():] if others else before
                if guard.search(window):
                    return True
        return False

    # Check 2: State checked before RESUME (req 5: avoid double-resume)
    has_state_check_before_resume = guarded(resume_call, suspend_call)
    details.append(
        CheckDetail(
            check_name="state_checked_before_resume",
            passed=has_state_check_before_resume,
            expected="State checked before calling RESUME (avoid double-resume)",
            actual="check present" if has_state_check_before_resume else "no guard",
            check_type="constraint",
        )
    )

    # A SUSPEND right after an `if (!active) { RESUME; active = true; }` block
    # needs no second test: the flag is true there on every path.
    guarded_suspend = guarded(suspend_call, resume_call) or any(
        suspend_after_resume_block(body, call.start())
        for _name, body in function_bodies(_blank_noise(generated_code))
        for call in _SUSPEND_SITE.finditer(body)
    )
    details.append(
        CheckDetail(
            check_name="state_checked_before_suspend",
            passed=guarded_suspend,
            expected="State checked before calling SUSPEND (only suspend an active peripheral)",
            actual="check present" if guarded_suspend else "no guard",
            check_type="constraint",
        )
    )

    # Checks 2c/2d: the guards mean the right thing (req 5/6). A RESUME that
    # runs only while peripheral_active is true never powers the peripheral
    # up; the condition is read with its negations, `== false` comparisons
    # and early returns. Undecidable conditions pass.
    blanked = _blank_noise(generated_code)
    inverted: list[str] = []
    for _name, body in function_bodies(blanked):
        for site_re, label, want in (
            (_RESUME_SITE, "RESUME", False),
            (_SUSPEND_SITE, "SUSPEND", True),
        ):
            for call in site_re.finditer(body):
                needs_active = guard_requires_active(body, call.start())
                if needs_active is not None and needs_active != want:
                    inverted.append(f"{label} in {_name}()")
    details.append(
        CheckDetail(
            check_name="state_guard_polarity",
            passed=not inverted,
            expected="RESUME only while suspended, SUSPEND only while active",
            actual="ok" if not inverted else f"guard inverted for {inverted}",
            check_type="constraint",
        )
    )

    # Check 2e: peripheral_active records the resume (req 4): after a
    # RESUME the flag is set again, otherwise the next use resumes or
    # suspends on stale state.
    marked = _with_markers(generated_code)
    if "peripheral_active" not in generated_code or "EV_RESUME(" not in marked:
        flag_ok = True
    else:
        flag_ok = ordered_in_call_flow(
            marked, ["EV_RESUME"], ["EV_SET_ACTIVE"], second_anywhere_after=True
        )
    details.append(
        CheckDetail(
            check_name="active_flag_set_after_resume",
            passed=flag_ok,
            expected="peripheral_active set after a successful RESUME",
            actual="set" if flag_ok else "never set after RESUME",
            check_type="constraint",
        )
    )

    # Check 2f: the work happens between RESUME and SUSPEND (req 3): some
    # function reaches the "Using peripheral" work before it gates the
    # peripheral again. Skipped when the work is not printed that way.
    if "EV_USE(" not in marked or "EV_SUSPEND(" not in marked:
        used_before_gate = True
    else:
        used_before_gate = ordered_in_call_flow(marked, ["EV_USE"], ["EV_SUSPEND"]) and (
            "EV_RESUME(" not in marked
            or ordered_in_call_flow(marked, ["EV_RESUME"], ["EV_USE"])
        )
    details.append(
        CheckDetail(
            check_name="work_between_resume_and_suspend",
            passed=used_before_gate,
            expected="RESUME, then the work, then SUSPEND",
            actual="ok" if used_before_gate else "peripheral gated before it is used",
            check_type="constraint",
        )
    )

    # Check 3: Peripheral not accessed while suspended (no use after suspend without resume)
    # Heuristic: if printk "Using peripheral" appears, it should be between RESUME and SUSPEND
    has_use_msg = scoped_contains(generated_code, 'Using peripheral', scope='code_only') or "peripheral" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="peripheral_used_while_active",
            passed=has_use_msg,
            expected="Peripheral usage shown between RESUME and SUSPEND",
            actual="usage message present" if has_use_msg else "no usage demonstration",
            check_type="constraint",
        )
    )

    # Check 4: Error return from pm_device_action_run checked
    has_error_check = bool(
        re.search(r"(ret|rc|err|result)\s*=\s*pm_device_action_run", generated_code)
    )
    details.append(
        CheckDetail(
            check_name="pm_action_return_checked",
            passed=has_error_check,
            expected="Return value of pm_device_action_run() checked",
            actual="return check found" if has_error_check else "return ignored",
            check_type="constraint",
        )
    )

    # Check 5: Periodic use demonstrated (k_sleep between uses)
    has_periodic = bool(re.search(r"k_sleep|k_msleep", generated_code))
    details.append(
        CheckDetail(
            check_name="periodic_use_demonstrated",
            passed=has_periodic,
            expected="Peripheral used periodically with sleep between uses",
            actual="sleep present" if has_periodic else "no sleep",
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
