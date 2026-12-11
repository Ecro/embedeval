"""Behavioral checks for NVS wear-leveling awareness."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import extract_numeric, find_in_code
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import function_bodies
from embedeval.check_utils import _blank_code_noise, _brace_span, _call_sites, _enclosing_function

# Result-checking helpers (same text in storage-006/007/008).
_PRINTERS = {
    "printk", "printf", "LOG_INF", "LOG_ERR", "LOG_WRN", "LOG_DBG", "LOG_PRINTK", "puts",
}
_COND_KEYWORDS = {"if", "while", "switch", "for"}


_NVS_FLOW_APIS = {"nvs_write", "nvs_delete", "nvs_calc_free_space"}


def _nvs_flow(code: str, depth: int = 3) -> list[str]:
    """NVS calls main() makes, in source order, with helper calls expanded
    (up to ``depth`` levels; each loop body counted once)."""
    bodies = dict(function_bodies(_blank_code_noise(code)))

    def walk(name: str, budget: int, seen: frozenset[str]) -> list[str]:
        out: list[str] = []
        for m in re.finditer(r"\b(\w+)\s*\(", bodies.get(name, "")):
            callee = m.group(1)
            if callee in _NVS_FLOW_APIS:
                out.append(callee)
            elif budget > 0 and callee in bodies and callee not in seen:
                out += walk(callee, budget - 1, seen | {callee})
        return out

    return walk("main", depth, frozenset({"main"}))


def _has_subsequence(seq: list[str], wanted: list[str]) -> bool:
    it = iter(seq)
    return all(any(x == w for x in it) for w in wanted)


def _statement_prefix(code: str, pos: int) -> str:
    """Text of the statement that contains ``pos``, up to ``pos``."""
    depth = 0
    i = pos - 1
    while i >= 0:
        ch = code[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth -= 1
        elif ch in ";{}" and depth <= 0:
            break
        i -= 1
    return code[i + 1 : pos]


def _statement_end(code: str, pos: int) -> int:
    depth = 0
    for i in range(pos, len(code)):
        ch = code[i]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == ";" and depth <= 0:
            return i
        elif ch in "{}" and depth <= 0:
            return i
    return len(code)


def _function_end(code: str, pos: int) -> int:
    """End offset of the function body containing ``pos``."""
    depth = 0
    for i in range(pos - 1, -1, -1):
        if code[i] == "}":
            depth += 1
        elif code[i] == "{":
            if depth == 0:
                # walk outwards to the outermost brace (the function body)
                outer = i
                d = 0
                for j in range(i - 1, -1, -1):
                    if code[j] == "}":
                        d += 1
                    elif code[j] == "{":
                        if d == 0:
                            outer = j
                        else:
                            d -= 1
                return _brace_span(code, outer)
            depth -= 1
    return len(code)


def _condition_texts(window: str) -> list[str]:
    """Contents of every if/while/switch (...) header in ``window``."""
    out = []
    for m in re.finditer(r"\b(?:if|while|switch)\s*\(", window):
        depth = 1
        j = m.end()
        while j < len(window) and depth:
            depth += {"(": 1, ")": -1}.get(window[j], 0)
            j += 1
        out.append(window[m.end() : j - 1])
    return out


def _site_kind(code: str, pos: int) -> str:
    """'checked', 'return' (result propagated) or 'unchecked'."""
    prefix = _statement_prefix(code, pos)
    if re.search(r"\(\s*void\s*\)\s*$", prefix):
        return "unchecked"
    unclosed: list[int] = []
    for i, ch in enumerate(prefix):
        if ch == "(":
            unclosed.append(i)
        elif ch == ")" and unclosed:
            unclosed.pop()
    if unclosed:
        heads = []
        for p in unclosed:
            tok = re.search(r"(\w+)\s*$", prefix[:p])
            heads.append(tok.group(1) if tok else "")
        if heads[-1] in _PRINTERS:
            return "unchecked"
        if any(h in _COND_KEYWORDS for h in heads):
            return "checked"
        if re.match(r"\s*return\b", prefix):
            return "return"
        return "checked"  # wrapped in a checking macro or helper
    if re.search(r"\?\s*$|[!<>=]=\s*$|[<>]\s*$|&&\s*$|\|\|\s*$", prefix):
        return "checked"  # part of a comparison or ternary
    if re.match(r"\s*return\b", prefix):
        return "return"
    m = re.search(
        r"([A-Za-z_]\w*)((?:\s*(?:\.|->)\s*\w+|\s*\[[^\]]*\])*)\s*[|+&]?=\s*"
        r"(?:\(\s*[\w\s\*]+\)\s*)?$",
        prefix,
    )
    if not m:
        return "unchecked"
    if m.group(2):
        return "checked"  # stored in a struct/array: accept
    var = m.group(1)
    end = _statement_end(code, pos)
    stop = _function_end(code, pos)
    window = code[end:stop]
    reassign = re.search(rf"(?<![=!<>])\b{var}\s*=(?!=)", window)
    if reassign:
        window = window[: reassign.start()]
    if any(re.search(rf"\b{var}\b", c) for c in _condition_texts(window)):
        return "checked"
    if re.search(rf"\b{var}\b[^;]*\?", window):
        return "checked"
    if re.search(rf"\breturn\b[^;]*\b{var}\b", window):
        return "return"
    return "unchecked"


def unchecked_call_sites(code: str, api: str, _seen: frozenset = frozenset()) -> list[str]:
    """Call sites of ``api`` whose result is never tested.

    A result counts as tested when the call sits in an if/while/switch
    condition or comparison, or is assigned to a variable that a later
    condition (before the variable is reassigned) reads. A result that is
    returned to the caller moves the duty up: every call site of the
    enclosing function must then be tested in turn (main() and functions the
    program never calls, e.g. interfaces the grader calls, end the chain).
    """
    noise_free = _blank_code_noise(code)
    bad: list[str] = []
    for pos in _call_sites(noise_free, api):
        kind = _site_kind(noise_free, pos)
        func = _enclosing_function(noise_free, pos)
        line = noise_free.count("\n", 0, pos) + 1
        if kind == "unchecked":
            bad.append(f"{api}() at line {line}")
        elif kind == "return" and func and func != "main" and func not in _seen:
            bad.extend(unchecked_call_sites(code, func, _seen | {api, func}))
    return bad


def _free_space_gates_write(code: str) -> bool:
    """A free-space figure from nvs_calc_free_space() is compared with a
    needed size (not just tested for an error) before an nvs_write()."""
    nf = _blank_code_noise(code)
    names = [r"nvs_calc_free_space\s*\([^)]*\)"]
    for m in re.finditer(r"\b([A-Za-z_]\w*)\s*=\s*(?:\(\s*[\w\s\*]+\)\s*)?nvs_calc_free_space\s*\(", nf):
        names.append(rf"\b{m.group(1)}\b")
    writes = _call_sites(nf, "nvs_write")
    for m in re.finditer(r"\b(?:if|while)\s*\(", nf):
        depth, j = 1, m.end()
        while j < len(nf) and depth:
            depth += {"(": 1, ")": -1}.get(nf[j], 0)
            j += 1
        cond = nf[m.end() : j - 1]
        compared = False
        for name in names:
            for hit in re.finditer(name, cond):
                after = cond[hit.end() :]
                before = cond[: hit.start()]
                right = re.match(r"\s*\)?\s*(<=?|>=?)\s*(.*)", after)
                left = re.search(r"(\S+)\s*(<=?|>=?)\s*(?:\(\s*[\w\s\*]+\)\s*)?$", before)
                if right and not re.match(r"\(?\s*0[uU]?\b(?!\s*[+*])", right.group(2)):
                    compared = True
                if left and not re.fullmatch(r"\(?0[uU]?", left.group(1)):
                    compared = True
        if not compared:
            continue
        func = _enclosing_function(nf, m.start())
        if any(w > m.start() and _enclosing_function(nf, w) == func for w in writes):
            return True
        # the write may sit in a helper called after the check
        if any(
            re.search(rf"\b{re.escape(h)}\s*\(", nf[j:]) and re.search(r"\bnvs_write\s*\(", b)
            for h, b in function_bodies(code)
            if h != func
        ):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate NVS wear-leveling behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: nvs_mount before write/delete (correct ordering), following
    # calls into helpers. Whole-file offsets inverted as soon as a
    # write_u32() helper was defined above the main() that mounts first.
    mount_first = ordered_in_call_flow(
        generated_code, ["nvs_mount"], ["nvs_write"]
    ) and ordered_in_call_flow(generated_code, ["nvs_mount"], ["nvs_delete"])
    write_pos = find_in_code(generated_code, "nvs_write")
    details.append(
        CheckDetail(
            check_name="mount_before_io",
            passed=mount_first,
            expected="nvs_mount() before nvs_write/nvs_delete",
            actual="correct order" if mount_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: nvs_calc_free_space called after writes
    # (call flow, for the same helper-above-main reason as check 1)
    free_after_write = ordered_in_call_flow(
        generated_code,
        ["nvs_write"],
        ["nvs_calc_free_space"],
        second_anywhere_after=True,
    )
    details.append(
        CheckDetail(
            check_name="free_space_checked_after_write",
            passed=free_after_write,
            expected="nvs_calc_free_space() called after nvs_write()",
            actual="correct" if free_after_write else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: nvs_delete before second free-space check
    # Judged on main's call flow (helpers expanded): the writes, a free-space
    # check, a delete, then another free-space check. Whole-file offsets
    # broke when one print_free_space() helper above main did every check.
    delete_before_second_free = _has_subsequence(
        _nvs_flow(generated_code),
        ["nvs_write", "nvs_calc_free_space", "nvs_delete", "nvs_calc_free_space"],
    )
    details.append(
        CheckDetail(
            check_name="delete_before_second_free_check",
            passed=delete_before_second_free,
            expected="nvs_delete() before second nvs_calc_free_space() call",
            actual="correct" if delete_before_second_free else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 4: ENOSPC handled gracefully (not aborting on it)
    has_enospc = scoped_contains(generated_code, 'ENOSPC', scope='code_only')
    details.append(
        CheckDetail(
            check_name="enospc_graceful_handling",
            passed=has_enospc,
            expected="ENOSPC checked and handled gracefully",
            actual="present" if has_enospc else "missing (may abort on full storage)",
            check_type="constraint",
        )
    )

    # Check 5: sector_count small enough to trigger wear awareness (<=4)
    # Resolve a #define'd count (fs.sector_count = NVS_SECTOR_COUNT;).
    count = extract_numeric(generated_code, r"sector_count\s*=\s*(\w+?)U?\b")
    sector_count_ok = count is not None and count <= 4
    actual_count = "not found" if count is None else str(count)
    details.append(
        CheckDetail(
            check_name="small_sector_count",
            passed=sector_count_ok,
            expected="sector_count <= 4 (small, to trigger wear awareness)",
            actual=f"sector_count={actual_count}",
            check_type="constraint",
        )
    )

    # Check 6: the nvs_mount() result is tested (prompt: "check return value")
    bad_mount = unchecked_call_sites(generated_code, "nvs_mount")
    details.append(
        CheckDetail(
            check_name="mount_result_checked",
            passed=_call_sites(_blank_code_noise(generated_code), "nvs_mount") != [] and not bad_mount,
            expected="nvs_mount() return value tested",
            actual="checked" if not bad_mount else f"ignored: {bad_mount}",
            check_type="constraint",
        )
    )

    # Check 7: every nvs_write() result is tested ("Handle all errors with
    # return codes"); a result returned to the caller must be tested there
    bad_writes = unchecked_call_sites(generated_code, "nvs_write")
    details.append(
        CheckDetail(
            check_name="write_results_checked",
            passed=not bad_writes,
            expected="every nvs_write() return value tested",
            actual="checked" if not bad_writes else f"ignored: {bad_writes}",
            check_type="constraint",
        )
    )

    # Check 8: free space compared with the size needed before writing
    gated = _free_space_gates_write(generated_code)
    details.append(
        CheckDetail(
            check_name="free_space_checked_before_write",
            passed=gated,
            expected="nvs_calc_free_space() result compared with the needed size before nvs_write()",
            actual="present" if gated else "no free-space comparison gates a write",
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
