"""Behavioral checks for PM device with state tracking."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments, extract_function_body, function_bodies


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


_GLOBAL_DECL = re.compile(
    r"^(?:static\s+)?(?:volatile\s+)?(?:enum\s+\w+|bool|_Bool|int|unsigned(?:\s+int)?|"
    r"u?int(?:8|16|32)_t|atomic_t|\w+_t)\s+(\w+)\s*(?:=\s*([^;]+))?;",
    re.MULTILINE,
)


def _state_vars(blanked: str, body: str) -> dict[str, str | None]:
    """File-scope variables the callback reads: name -> initializer (or None)."""
    found: dict[str, str | None] = {}
    for m in _GLOBAL_DECL.finditer(blanked):
        if re.search(rf"\b{m.group(1)}\b", body):
            found[m.group(1)] = m.group(2).strip() if m.group(2) else None
    return found


def _action_branches(body: str, action: str, bodies: dict[str, str]) -> list[str]:
    """Code run for ``action``: its switch case or if-block, plus helpers it calls."""
    branch = None
    case = re.search(rf"\bcase\s+{action}\s*:", body)
    if case:
        end = re.compile(r"\bcase\b[^:]*:|\bdefault\s*:").search(body, case.end())
        branch = body[case.end() : end.start() if end else len(body)]
    else:
        for cond, t0, t1, _e0, _e1 in _if_statements(body):
            if action in cond and "==" in cond:
                branch = body[t0:t1]
                break
    if branch is None:
        return []
    texts = [branch]
    for call in re.finditer(r"\b(\w+)\s*\(", branch):
        helper = bodies.get(call.group(1))
        if helper is not None and helper not in texts:
            texts.append(helper)
    return texts


def _assign_re(var: str) -> "re.Pattern[str]":
    return re.compile(
        rf"\b{var}\s*(?:\[[^\]]*\]\s*)?=(?!=)|\batomic_(?:set|cas)\s*\(\s*&\s*{var}\b"
    )


def _pm_state_checks(generated_code: str) -> list[CheckDetail]:
    """Per-branch duplicate-transition guards of my_pm_action (req 5)."""
    blanked = _blank_noise(generated_code)
    body = extract_function_body(blanked, "my_pm_action")
    bodies = dict(function_bodies(blanked))
    results: dict[str, tuple[bool, str]] = {}
    if body is None:
        for name in ("duplicate_rejected_per_action", "state_recorded_per_action",
                     "state_checked_before_update", "duplicate_guard_polarity"):
            results[name] = (True, "callback not found (other checks judge it)")
    else:
        svars = _state_vars(blanked, body)
        rejected, recorded, ordered, polarity = [], [], [], []
        for label, action, want_active in (
            ("SUSPEND", "PM_DEVICE_ACTION_SUSPEND", False),
            ("RESUME", "PM_DEVICE_ACTION_RESUME", True),
        ):
            texts = _action_branches(body, action, bodies)
            if not texts:
                continue
            if not any("EALREADY" in t for t in texts):
                rejected.append(label)
            assigns = [
                (t, m.start())
                for t in texts
                for v in svars
                for m in _assign_re(v).finditer(t)
            ]
            if svars and not assigns:
                recorded.append(label)
            for t in texts:
                pos = t.find("EALREADY")
                if pos == -1:
                    continue
                needs = guard_requires_active(t, pos)
                if needs is not None and needs != want_active:
                    polarity.append(label)
                first_assign = min(
                    (m.start() for v in svars for m in _assign_re(v).finditer(t)),
                    default=-1,
                )
                first_check = min(
                    (t0 for cond, t0, *_ in _if_statements(t)
                     if any(re.search(rf"\b{v}\b", cond) for v in svars)),
                    default=-1,
                )
                if first_assign != -1 and first_check != -1 and first_assign < first_check:
                    ordered.append(label)
        results["duplicate_rejected_per_action"] = (
            not rejected, "ok" if not rejected else f"no -EALREADY in {rejected} handling")
        results["state_recorded_per_action"] = (
            not recorded, "ok" if not recorded else f"state never updated by {recorded}")
        results["state_checked_before_update"] = (
            not ordered, "ok" if not ordered else f"state assigned before its check in {ordered}")
        results["duplicate_guard_polarity"] = (
            not polarity, "ok" if not polarity else f"-EALREADY guard inverted in {polarity}")
        # Initial state is active (req 3).
        init_bad = []
        for v, init in svars.items():
            if init is None:
                continue
            if re.fullmatch(r"[A-Z][A-Z0-9_]*", init):
                meaning = _word_meaning(init)
            elif init in ("true", "1", "false", "0"):
                name_meaning = _word_meaning(v)
                meaning = None if name_meaning is None else (name_meaning == (init in ("true", "1")))
            else:
                meaning = None
            if meaning is False:
                init_bad.append(f"{v} = {init}")
        results["initial_state_active"] = (
            not init_bad, "ok" if not init_bad else f"starts suspended: {init_bad}")
    expected = {
        "duplicate_rejected_per_action": "SUSPEND and RESUME each return -EALREADY on a duplicate",
        "state_recorded_per_action": "SUSPEND and RESUME each record the new state",
        "state_checked_before_update": "state checked before it is changed",
        "duplicate_guard_polarity": "-EALREADY when already in the target state",
        "initial_state_active": "state variable initialized to active",
    }
    return [
        CheckDetail(check_name=name, passed=ok, expected=expected[name],
                    actual=actual, check_type="constraint")
        for name, (ok, actual) in results.items()
    ]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PM state tracking behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: State variable checked before transition (not just assigned)
    # (LLM failure: assigning new state without reading old state first)
    has_state_check = bool(
        re.search(
            r"(if\s*\([^)]*state[^)]*\)|if\s*\([^)]*suspend[^)]*\)|"
            r"if\s*\([^)]*active[^)]*\))",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="state_checked_before_transition",
            passed=has_state_check,
            expected="State variable checked (if statement) before applying transition",
            actual="present" if has_state_check else "missing",
            check_type="constraint",
        )
    )

    # Check 2: -EALREADY returned for duplicate suspend
    # (LLM failure: accepting duplicate suspend and returning 0)
    has_ealready = scoped_contains(generated_code, 'EALREADY', scope='code_only')
    details.append(
        CheckDetail(
            check_name="ealready_returned_for_duplicate",
            passed=has_ealready,
            expected="-EALREADY returned for duplicate transitions",
            actual="present" if has_ealready else "missing (duplicate silently accepted)",
            check_type="constraint",
        )
    )

    # Check 3: Both SUSPEND and RESUME paths update state variable
    # (LLM failure: only SUSPEND updates state, RESUME does not)
    suspend_updates = bool(
        re.search(
            r"SUSPEND.*?(?:state|suspended|active)\s*=",
            generated_code,
            re.DOTALL | re.IGNORECASE,
        )
    )
    resume_updates = bool(
        re.search(
            r"RESUME.*?(?:state|suspended|active)\s*=",
            generated_code,
            re.DOTALL | re.IGNORECASE,
        )
    )
    both_update_state = suspend_updates and resume_updates
    details.append(
        CheckDetail(
            check_name="both_transitions_update_state",
            passed=both_update_state,
            expected="Both SUSPEND and RESUME update the state variable",
            actual=f"suspend_updates={suspend_updates}, resume_updates={resume_updates}",
            check_type="constraint",
        )
    )

    # Check 4: -ENOTSUP returned for unknown actions
    # (LLM failure: no default case, unknown actions silently return 0)
    has_enotsup = scoped_contains(generated_code, 'ENOTSUP', scope='code_only')
    details.append(
        CheckDetail(
            check_name="enotsup_for_unknown_actions",
            passed=has_enotsup,
            expected="-ENOTSUP returned for unrecognized actions",
            actual="present" if has_enotsup else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Callback called twice for same action (duplicate test in main)
    # (LLM failure: only calling suspend once, never testing the duplicate path)
    suspend_call_count = generated_code.count("PM_DEVICE_ACTION_SUSPEND")
    duplicate_tested = suspend_call_count >= 2
    details.append(
        CheckDetail(
            check_name="duplicate_transition_tested",
            passed=duplicate_tested,
            expected="PM_DEVICE_ACTION_SUSPEND appears >= 2 times (definition + duplicate call test)",
            actual=f"suspend_references={suspend_call_count}",
            check_type="constraint",
        )
    )

    # Checks 6-10: the duplicate-transition state machine, per action.
    details.extend(_pm_state_checks(generated_code))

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
