"""Behavioral checks for LittleFS Mount with Format-on-Failure Recovery."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments
from embedeval.check_utils import _blank_code_noise, _brace_span, _call_sites, _enclosing_function

# Result-checking helpers (same text in storage-005/006/008).
_PRINTERS = {
    "printk", "printf", "LOG_INF", "LOG_ERR", "LOG_WRN", "LOG_DBG", "LOG_PRINTK", "puts",
}
_COND_KEYWORDS = {"if", "while", "switch", "for"}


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


def result_tested_before(code: str, funcs: list[str], marker: str) -> bool | None:
    """True when the print containing ``marker`` runs only after the result of
    the last call (in the same function) to one of ``funcs`` was tested; None
    when no such print exists."""
    noise_free = _blank_code_noise(code)
    blanked = blank_comments(code)
    prints = [m.start() for m in re.finditer(re.escape(marker), blanked)]
    if not prints:
        return None
    sites = sorted(p for f in funcs for p in _call_sites(noise_free, f))
    for p in prints:
        before = [s for s in sites if s < p and _enclosing_function(noise_free, s) == _enclosing_function(noise_free, p)]
        if not before:
            return False
        s = before[-1]
        prefix = _statement_prefix(noise_free, s)
        if re.search(r"\b(?:if|while|switch)\s*\(", prefix) or re.search(r"[!<>=]=\s*$|[<>]\s*$|\?\s*$", prefix):
            continue
        m = re.search(r"\b([A-Za-z_]\w*)\s*=\s*(?:\(\s*[\w\s\*]+\)\s*)?$", prefix)
        if not m:
            return False
        between = noise_free[_statement_end(noise_free, s) : p]
        if not any(re.search(rf"\b{m.group(1)}\b", c) for c in _condition_texts(between)):
            if not re.search(rf"\b{m.group(1)}\b[^;]*\?", between):
                return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate LittleFS mount recovery behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: every fs_mount() return value checked, the remount after
    # formatting included (a result returned to the caller must be tested there)
    bad_mount = unchecked_call_sites(generated_code, "fs_mount")
    mount_checked = bool(_call_sites(_blank_code_noise(generated_code), "fs_mount")) and not bad_mount
    details.append(
        CheckDetail(
            check_name="mount_return_checked",
            passed=mount_checked,
            expected="fs_mount() return value captured and checked",
            actual="checked" if mount_checked else f"ignored: {bad_mount or 'no fs_mount()'}",
            check_type="constraint",
        )
    )

    # Check 1b: "FS MOUNTED OK" only once storage_mount() reported success
    guarded = result_tested_before(generated_code, ["storage_mount", "fs_mount"], "MOUNTED OK")
    details.append(
        CheckDetail(
            check_name="mounted_ok_after_result_checked",
            passed=guarded is not False,
            expected="FS MOUNTED OK printed only after storage_mount() succeeded",
            actual="guarded" if guarded is not False else "printed before the mount result is tested",
            check_type="constraint",
        )
    )

    # Check 2: fs_mkfs after failed mount (correct recovery ordering)
    mount_pos = find_in_code(generated_code, "fs_mount")
    mkfs_pos = find_in_code(generated_code, "fs_mkfs")
    mkfs_after_mount = mkfs_pos != -1 and mount_pos != -1 and mount_pos < mkfs_pos
    details.append(
        CheckDetail(
            check_name="mkfs_after_failed_mount",
            passed=mkfs_after_mount,
            expected="fs_mkfs() called after fs_mount() failure",
            actual="correct order" if mkfs_after_mount else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: fs_mkfs return value checked
    bad_mkfs = unchecked_call_sites(generated_code, "fs_mkfs")
    mkfs_checked = bool(_call_sites(_blank_code_noise(generated_code), "fs_mkfs")) and not bad_mkfs
    details.append(
        CheckDetail(
            check_name="mkfs_return_checked",
            passed=mkfs_checked,
            expected="fs_mkfs() return value checked",
            actual="checked" if mkfs_checked else f"format errors ignored: {bad_mkfs}",
            check_type="constraint",
        )
    )

    # Check 4: Success message after mount
    has_ok = scoped_contains(generated_code, 'FS MOUNTED OK', scope='code_only') or scoped_contains(generated_code, 'MOUNTED', scope='code_only') or "mounted" in generated_code.lower()
    details.append(
        CheckDetail(
            check_name="mount_success_printed",
            passed=has_ok,
            expected="Success message printed after mount",
            actual="present" if has_ok else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Warning message on first mount failure
    has_warning = (
        "formatting" in generated_code.lower()
        or "format" in generated_code.lower()
        or ("failed" in generated_code.lower() and "mount" in generated_code.lower())
    )
    details.append(
        CheckDetail(
            check_name="warning_on_mount_failure",
            passed=has_warning,
            expected="Warning message printed when first mount fails",
            actual="present" if has_warning else "missing (silent failure path)",
            check_type="constraint",
        )
    )

    # Check 6: File I/O after mount (fs_open or fs_write)
    has_file_io = scoped_contains(generated_code, 'fs_open', scope='code_only') or scoped_contains(generated_code, 'fs_write', scope='code_only')
    details.append(
        CheckDetail(
            check_name="file_io_after_mount",
            passed=has_file_io,
            expected="File I/O performed after successful mount",
            actual="present" if has_file_io else "missing (no filesystem use after mount)",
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
