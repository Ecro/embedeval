"""Behavioral checks for NVS key-value store."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, function_bodies
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains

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
    """Validate NVS behavioral properties."""
    details: list[CheckDetail] = []

    # Mount-before-I/O and write-then-read are graded at L2 by the hidden
    # Ztest suite (checks/ztest/): with helper functions the text order of
    # nvs_mount/nvs_write/nvs_read says nothing about the call order.

    # Check 3: sector_size configured
    has_sector_size = scoped_contains(generated_code, 'sector_size', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sector_size_configured",
            passed=has_sector_size,
            expected="NVS sector_size set in nvs_fs config",
            actual="present" if has_sector_size else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Error handling for mount/write/read
    has_error = scoped_contains(generated_code, '< 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="nvs_error_handling",
            passed=has_error,
            expected="Error checks on NVS API return values",
            actual="present" if has_error else "missing",
            check_type="constraint",
        )
    )

    # Check 5: NVS ID > 0 (ID 0 is reserved in some implementations)
    has_id = scoped_contains(generated_code, 'NVS_ID', scope='code_only') or "nvs_id" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="nvs_id_defined",
            passed=has_id,
            expected="NVS ID defined for key identification",
            actual="present" if has_id else "missing",
            check_type="exact_match",
        )
    )

    # A failed write must stop main() with an error ("Handle all errors with
    # return codes"). The hidden suite cannot make nvs_write fail on demand, so
    # this follows the nvs_write result through nvs_store_put() (or any helper)
    # to main() and requires the failure branch to return / goto / record an
    # error that is returned. A branch that only prints does not count.
    put_checked = call_result_checked(generated_code, "nvs_write")
    details.append(
        CheckDetail(
            check_name="write_failure_stops_main",
            passed=put_checked,
            expected="nvs_write/nvs_store_put failure returned from main()",
            actual="handled" if put_checked else "write failure ignored or only printed",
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
