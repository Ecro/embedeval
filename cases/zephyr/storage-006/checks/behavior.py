"""Behavioral checks for Wear-Aware Flash Write with Sector Rotation."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import _blank_code_noise, _brace_span, _call_sites, _enclosing_function

# Result-checking helpers (same text in storage-005/007/008).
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


def _sector_index_wraps(code: str) -> bool:
    """The rotated sector index is wrapped back into range: a modulo on an
    incremented index, a reset to 0 when it reaches the limit, or a mask."""
    nf = _blank_code_noise(code)
    patterns = [
        r"\+\s*1[uU]?\s*\)\s*%",  # (idx + 1) % N
        r"%=",  # idx %= N
        r"\+\+\s*\w+\s*\)?\s*%|\w+\s*\+\+\s*\)?\s*%",  # (++idx) % N
        # if (idx >= N) idx = 0;  /  if (++idx == N) { idx = 0; }
        r"\bif\s*\(\s*(?:\+\+\s*)?(\w+)(?:\s*\+\+)?\s*(?:>=|==|>)\s*[^)]+\)\s*\{?\s*\1\s*=\s*0[uU]?\s*;",
        # if (idx + 1 >= N) idx = 0; else idx++;
        r"\bif\s*\(\s*\(?\s*(\w+)\s*\+\s*1[uU]?\s*\)?\s*(?:>=|==|>)\s*[^)]+\)\s*\{?\s*\1\s*=\s*0[uU]?\s*;",
        r"\?\s*0[uU]?\s*:|:\s*0[uU]?\s*;",  # ternary wrap
        r"\+\s*1[uU]?\s*\)\s*&\s*\(",  # (idx + 1) & (N - 1)
        r"\^=\s*1[uU]?\b",  # two sectors: idx ^= 1
    ]
    return any(re.search(p, nf) for p in patterns)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate wear-aware flash write behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: flash_erase before flash_write (mandatory for flash)
    erase_pos = find_in_code(generated_code, "flash_erase")
    write_pos = find_in_code(generated_code, "flash_write")
    erase_before_write = erase_pos != -1 and write_pos != -1 and erase_pos < write_pos
    details.append(
        CheckDetail(
            check_name="erase_before_write",
            passed=erase_before_write,
            expected="flash_erase() appears before flash_write() (erase required before flash write)",
            actual="correct order" if erase_before_write else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Write count incremented after successful write
    write_count_inc = bool(
        re.search(r'write_count\[.*\]\s*\+\+', generated_code)
        or re.search(r'write_count\[.*\]\s*\+=\s*1', generated_code)
        or re.search(r'\+\+\s*write_count', generated_code)
    )
    details.append(
        CheckDetail(
            check_name="write_count_incremented",
            passed=write_count_inc,
            expected="Write count incremented after each successful write",
            actual="present" if write_count_inc else "missing (write count not updated)",
            check_type="constraint",
        )
    )

    # Check 3: every flash_erase() / flash_write() result is tested (a result
    # returned to the caller must be tested there)
    bad_erase = unchecked_call_sites(generated_code, "flash_erase")
    details.append(
        CheckDetail(
            check_name="flash_erase_return_checked",
            passed=not bad_erase,
            expected="Return value of every flash_erase() checked",
            actual="checked" if not bad_erase else f"ignored: {bad_erase}",
            check_type="constraint",
        )
    )
    bad_write = unchecked_call_sites(generated_code, "flash_write")
    details.append(
        CheckDetail(
            check_name="flash_write_return_checked",
            passed=not bad_write,
            expected="Return value of every flash_write() checked",
            actual="checked" if not bad_write else f"ignored: {bad_write}",
            check_type="constraint",
        )
    )

    # Check 3b: the rotated sector index wraps (modulo NUM_SECTORS)
    wraps = _sector_index_wraps(generated_code)
    details.append(
        CheckDetail(
            check_name="sector_index_wraps",
            passed=wraps,
            expected="next sector = (current + 1) modulo NUM_SECTORS",
            actual="wraps" if wraps else "index never wrapped (runs past the last sector)",
            check_type="constraint",
        )
    )

    # Check 4: Multiple writes performed (at least 3 calls in main)
    write_calls = len(re.findall(r'\bflash_write\b|\bwear_write\b', generated_code))
    details.append(
        CheckDetail(
            check_name="multiple_writes_performed",
            passed=write_calls >= 3,
            expected="At least 3 write operations performed",
            actual=f"found {write_calls} write call(s)",
            check_type="constraint",
        )
    )

    # Check 5: device_is_ready or similar device check
    has_ready_check = scoped_contains(generated_code, 'device_is_ready', scope='code_only') or scoped_contains(generated_code, 'IS_ENABLED', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_checked",
            passed=has_ready_check,
            expected="device_is_ready() called to verify flash device",
            actual="present" if has_ready_check else "missing (no device validation)",
            check_type="constraint",
        )
    )

    # Check 6: Write count reset on sector rotation
    has_reset = bool(re.search(r'write_count\w*(?:\[.*?\])?\s*=\s*0', generated_code)) or \
                bool(re.search(r'write_count\w*\s*=\s*\{0\}', generated_code)) or \
                scoped_contains(generated_code, 'memset', scope='code_only')
    details.append(
        CheckDetail(
            check_name="write_count_reset_on_rotation",
            passed=has_reset,
            expected="Write count reset when rotating to new sector",
            actual="reset found" if has_reset else "no write count reset on rotation",
            check_type="constraint",
        )
    )

    # Check 7: Success message printed
    has_ok_print = bool(re.search(
        r'printk\s*\([^)]*(?:OK|ok|success|written|sector)[^)]*\)', generated_code
    ))
    details.append(
        CheckDetail(
            check_name="success_printed",
            passed=has_ok_print,
            expected="Success message printed after each write",
            actual="present" if has_ok_print else "missing",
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
