"""Behavioral checks for Settings subsystem load/save."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, function_bodies
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code

# Settings calls that need the subsystem initialised first.
_OTHER_SETTINGS_CALLS = [
    "settings_register",
    "settings_save_one",
    "settings_save",
    "settings_save_subtree",
    "settings_delete",
    "settings_load",
    "settings_load_subtree",
    "settings_load_subtree_direct",
    "settings_runtime_set",
    "settings_runtime_get",
]

# --- error-handling and resource-flow helpers ---------------------------------

_ABORT_RE = re.compile(
    r"\b(?:return|goto|break|k_panic|k_oops|k_fatal_halt|sys_reboot|exit|abort)\b"
)


def _blank(code: str) -> str:
    """Blank comments and string-literal contents, keeping every offset."""

    def _sp(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    return re.sub(r'"(?:[^"\\\n]|\\.)*"', _sp, blank_comments(code))


def _match_close(text: str, pos: int, opener: str, closer: str) -> int:
    """Index of the closer matching the opener at ``pos`` (or len(text))."""
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == opener:
            depth += 1
        elif text[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _block_span(body: str, pos: int) -> tuple[int, int]:
    """(start, end) of the innermost ``{...}`` block holding ``pos``."""
    depth = 0
    for i in range(pos - 1, -1, -1):
        if body[i] == "}":
            depth += 1
        elif body[i] == "{":
            if depth == 0:
                return i, _match_close(body, i, "{", "}")
            depth -= 1
    return 0, len(body)


def _controlled(body: str, pos: int) -> tuple[int, int]:
    """Span of the statement or block starting at/after ``pos``."""
    while pos < len(body) and body[pos].isspace():
        pos += 1
    if pos < len(body) and body[pos] == "{":
        return pos, _match_close(body, pos, "{", "}")
    end = body.find(";", pos)
    return pos, (len(body) if end == -1 else end)


def _if_branches(body: str, cond_open: int) -> str:
    """Text of the then-branch and any else-branch of the if whose ``(`` is at cond_open."""
    cond_close = _match_close(body, cond_open, "(", ")")
    s, e = _controlled(body, cond_close + 1)
    text = body[s : e + 1]
    rest = body[e + 1 :]
    m = re.match(r"\s*else\b", rest)
    if m:
        s2, e2 = _controlled(body, e + 1 + m.end())
        text += body[s2 : e2 + 1]
    return text


def _later_return_uses(body: str, start: int, var: str) -> bool:
    return any(
        re.search(rf"\b{re.escape(var)}\b", m.group(1))
        for m in re.finditer(r"\breturn\b([^;]*);", body[start:])
    )


def _branch_handles(body: str, branches: str, after: int) -> bool:
    """The failure branch aborts, or records an error that is later returned."""
    if _ABORT_RE.search(branches):
        return True
    for m in re.finditer(r"\b(\w+)\s*(?:=|\|=)(?!=)", branches):
        if _later_return_uses(body, after, m.group(1)):
            return True
    return False


def _enclosing_if(body: str, pos: int) -> int | None:
    """Offset of the ``(`` of an if/while condition that contains ``pos``."""
    inner = None
    for m in re.finditer(r"\b(?:if|while)\s*\(", body[:pos]):
        op = m.end() - 1
        if _match_close(body, op, "(", ")") > pos:
            inner = op  # the innermost enclosing condition wins
    return inner


def _call_ends(body: str, site: int) -> int:
    op = body.find("(", site)
    return _match_close(body, op, "(", ")")


def _site_checked(body: str, site: int) -> str | None:
    """'handled' / 'propagated' / None for one call site in a function body."""
    cond = _enclosing_if(body, site)
    if cond is not None:
        cc = _match_close(body, cond, "(", ")")
        return "handled" if _branch_handles(body, _if_branches(body, cond), cc) else None
    stmt_start = max(body.rfind(c, 0, site) for c in ";{}") + 1
    stmt = body[stmt_start:site]
    if re.search(r"\breturn\b", stmt):
        return "propagated"
    m = re.search(r"([\w.\->\[\]]+)\s*(?:\|=|=)\s*(?:\([\w\s\*]+\)\s*)?$", stmt)
    if not m:
        return None
    var = m.group(1).split("->")[-1].split(".")[-1]
    var = re.sub(r"\[.*", "", var)
    end = body.find(";", _call_ends(body, site))
    nxt = re.search(rf"(?<![=!<>])\b{re.escape(var)}\s*=(?!=)", body[end + 1 :])
    window_end = end + 1 + nxt.start() if nxt else len(body)
    window = body[end + 1 : window_end]
    for im in re.finditer(r"\b(?:if|while)\s*\(", window):
        op = end + 1 + im.end() - 1
        cc = _match_close(body, op, "(", ")")
        if re.search(rf"\b{re.escape(var)}\b", body[op:cc]):
            if _branch_handles(body, _if_branches(body, op), cc):
                return "handled"
    if re.search(rf"\breturn\b[^;]*\b{re.escape(var)}\b", window):
        return "propagated"
    return None


def _is_void(code: str, func: str) -> bool:
    return bool(re.search(rf"\bvoid\s+{re.escape(func)}\s*\(", code))


def call_result_checked(code: str, api: str, depth: int = 3) -> bool:
    """True when some call of ``api`` has its result tested and a failure acted on.

    Accepts ``if (api(...) < 0) return``, ``ret = api(...); if (ret) {... goto
    out; }``, a recorded error that is returned later, and helpers that return
    the result to a caller who checks it in turn (followed ``depth`` levels).
    A failure branch that only prints does not count.
    """
    blanked = _blank(code)
    for name, body in function_bodies(blanked):
        if name == api:
            continue
        for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body):
            before = body[: m.start()].rstrip()
            if re.search(r"(?:[A-Za-z_]\w*|\*)$", before) and not re.search(
                r"\b(?:return|else|case)$", before
            ):
                continue  # declaration, not a call
            verdict = _site_checked(body, m.start())
            if verdict is None:
                continue
            if name == "main" or _is_void(blanked, name):
                return True
            if depth > 0 and call_result_checked(code, name, depth - 1):
                return True
    return False



def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate Settings subsystem behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: settings_subsys_init before save/load (correct ordering)
    init_pos = find_in_code(generated_code, "settings_subsys_init")
    save_pos = find_in_code(generated_code, "settings_save_one")
    load_pos = find_in_code(generated_code, "settings_load(")
    init_first = (
        init_pos != -1
        and save_pos != -1
        and load_pos != -1
        and init_pos < save_pos
        and init_pos < load_pos
    )
    details.append(
        CheckDetail(
            check_name="init_before_save_load",
            passed=init_first,
            expected="settings_subsys_init() before settings_save_one/settings_load",
            actual="correct order" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: settings_register before settings_load
    register_pos = find_in_code(generated_code, "settings_register")
    register_before_load = (
        register_pos != -1 and load_pos != -1 and register_pos < load_pos
    )
    details.append(
        CheckDetail(
            check_name="register_before_load",
            passed=register_before_load,
            expected="settings_register() before settings_load()",
            actual="correct order" if register_before_load else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: save before load (write-then-verify pattern)
    save_before_load = (
        save_pos != -1 and load_pos != -1 and save_pos < load_pos
    )
    details.append(
        CheckDetail(
            check_name="save_before_load",
            passed=save_before_load,
            expected="settings_save_one() before settings_load() (verify pattern)",
            actual="correct" if save_before_load else "wrong order",
            check_type="constraint",
        )
    )

    # Check 4: error handling present
    has_error = scoped_contains(generated_code, '< 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="error_handling",
            passed=has_error,
            expected="Error checks on Settings API return values",
            actual="present" if has_error else "missing",
            check_type="constraint",
        )
    )

    # Check 5: handler struct defined (settings_handler)
    has_handler = scoped_contains(generated_code, 'settings_handler', scope='code_only')
    details.append(
        CheckDetail(
            check_name="settings_handler_defined",
            passed=has_handler,
            expected="struct settings_handler defined for load callback",
            actual="present" if has_handler else "missing",
            check_type="exact_match",
        )
    )

    # Requirement 2: settings_subsys_init() before ANY other settings call,
    # followed through helpers (check 1 only compares it with save/load).
    init_first = ordered_in_call_flow(
        generated_code, ["settings_subsys_init"], _OTHER_SETTINGS_CALLS
    ) and not ordered_in_call_flow(
        generated_code, _OTHER_SETTINGS_CALLS, ["settings_subsys_init"]
    )
    details.append(
        CheckDetail(
            check_name="init_before_any_settings_call",
            passed=init_first,
            expected="settings_subsys_init() runs before register/save/load",
            actual="init first" if init_first else "another settings call runs before init",
            check_type="constraint",
        )
    )

    # Requirements 2, 7, 9: init, load and save results are checked and a
    # failure stops main() (return / goto / an error that is returned). A
    # branch that only prints does not count; results returned from helpers
    # are followed to their callers.
    for api, name in (
        ("settings_subsys_init", "init_result_checked"),
        ("settings_load", "load_result_checked"),
        ("settings_save_one", "save_result_checked"),
    ):
        checked = call_result_checked(generated_code, api)
        if not checked and api == "settings_load":
            checked = call_result_checked(generated_code, "settings_load_subtree")
        if not checked and api == "settings_save_one":
            checked = call_result_checked(generated_code, "settings_save")
        details.append(
            CheckDetail(
                check_name=name,
                passed=checked,
                expected=f"{api}() failure returned as an error",
                actual="handled" if checked else "result ignored or only printed",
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
