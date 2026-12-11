"""Behavioral checks for Atomic Config Update (Write-then-Commit)."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import function_bodies
from embedeval.check_utils import blank_comments
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import _blank_code_noise, _brace_span, _call_sites, _enclosing_function

# Result-checking helpers (same text in storage-005/006/007).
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


def _block_after(code: str, pos: int) -> tuple[int, int]:
    """(start, end) of the statement or braced block starting at ``pos``."""
    while pos < len(code) and code[pos].isspace():
        pos += 1
    if pos < len(code) and code[pos] == "{":
        return pos, _brace_span(code, pos)
    return pos, _statement_end(code, pos)


def _verify_gates_primary_write(code: str) -> bool:
    """The CONFIG_ID_PRIMARY write in config_commit() runs only when the
    readback compared equal: it sits inside the branch taken on a match, or
    after a mismatch branch that leaves (return/goto/break)."""
    nf = _blank_code_noise(code)
    head = re.search(r"\bconfig_commit\s*\([^;{)]*\)\s*\{", nf)
    if head:
        start = head.end() - 1
    else:
        # no config_commit(): judge the function holding the most writes
        counts = {}
        for w in _call_sites(nf, "nvs_write"):
            f = _enclosing_function(nf, w)
            counts[f] = counts.get(f, 0) + 1
        best = max(counts, key=counts.get, default=None)
        head = best and re.search(rf"\b{best}\s*\([^;{{)]*\)\s*\{{", nf)
        if not head:
            return False
        start = head.end() - 1
    body = nf[start : _brace_span(nf, start) + 1]
    primary_pos = -1
    for m in re.finditer(r"\bCONFIG_ID_PRIMARY\b", body):
        # the call this argument belongs to: a write, not a read/delete/print
        prefix = _statement_prefix(body, m.start())
        callee = re.findall(r"(\w+)\s*\(", prefix)
        if callee and not re.match(r"nvs_read|nvs_delete|printk|LOG_|if$|while$", callee[-1]):
            primary_pos = m.start()
            break
    if primary_pos == -1:
        writes = _call_sites(body, "nvs_write")
        if len(writes) < 2:
            return False
        primary_pos = writes[-1]
    # names of helpers that compare, and of variables holding a comparison
    comparing = r"\bmemcmp\s*\(|\bbcmp\s*\(|(?:\.|->)\s*(?:version|value)\b"
    helpers = [n for n, b in function_bodies(code) if n != "config_commit" and re.search(comparing, b)]
    tokens = [comparing] + [rf"\b{re.escape(h)}\s*\(" for h in helpers]
    for m in re.finditer(r"\b([A-Za-z_]\w*)\s*=(?!=)([^;]*)", body):
        if any(re.search(t, m.group(2)) for t in tokens[:]):
            tokens.append(rf"\b{m.group(1)}\b")
    for m in re.finditer(r"\bif\s*\(", body):
        if m.start() > primary_pos:
            break
        depth, j = 1, m.end()
        while j < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[j], 0)
            j += 1
        cond = body[m.end() : j - 1]
        if not any(re.search(t, cond) for t in tokens):
            continue
        b_start, b_end = _block_after(body, j)
        if b_start <= primary_pos <= b_end:
            return True
        if b_end < primary_pos and re.search(r"\b(?:return|goto|break)\b", body[b_start : b_end + 1]):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate atomic config update behavioral flow."""
    details: list[CheckDetail] = []

    # Use regex to find actual function call positions (not string literals in printk)
    def find_call_positions(code: str, func_name: str) -> list[int]:
        """Return list of positions where func_name( appears as a real call."""
        return [m.start() for m in re.finditer(r'\b' + re.escape(func_name) + r'\s*\(', code)]

    # The protocol lives in config_commit(); config_init() also reads, writes and
    # deletes (leftover-temp recovery), so whole-file offsets mix the two.
    commit = next((b for n, b in function_bodies(generated_code) if n == "config_commit"), None)
    flow = commit if commit is not None else generated_code
    # Calls only: a log line such as printk("nvs_write(TEMP) failed") is not a
    # write, and would otherwise be taken as the primary write.
    flow = strip_string_literals(blank_comments(flow))

    write_positions = find_call_positions(flow, "nvs_write")
    read_positions = find_call_positions(flow, "nvs_read")
    delete_positions = find_call_positions(flow, "nvs_delete")
    mount_positions = find_call_positions(generated_code, "nvs_mount")

    # Check 1: temp write → verify read → primary write ordering
    # Need at least two nvs_write calls and one nvs_read between them
    temp_write_pos = write_positions[0] if len(write_positions) >= 1 else -1
    primary_write_pos = write_positions[1] if len(write_positions) >= 2 else -1
    read_pos = read_positions[0] if read_positions else -1
    correct_order = (
        temp_write_pos != -1
        and read_pos != -1
        and primary_write_pos != -1
        and temp_write_pos < read_pos < primary_write_pos
    )
    details.append(
        CheckDetail(
            check_name="write_verify_commit_order",
            passed=correct_order,
            expected="nvs_write(temp) → nvs_read(verify) → nvs_write(primary) ordering",
            actual="correct order" if correct_order else "wrong order or in-place update",
            check_type="constraint",
        )
    )

    # Check 2: memcmp or field-by-field verification before primary write
    memcmp_pos = find_in_code(flow, "memcmp")
    # Also accept field-by-field comparison (e.g., read_back.field != expected)
    if memcmp_pos == -1:
        m = re.search(r'\b(?:read_back|readback|verify)\.\w+\s*!=', flow)
        memcmp_pos = m.start() if m else -1
    verify_before_commit = (
        memcmp_pos != -1
        and primary_write_pos != -1
        and memcmp_pos < primary_write_pos
    )
    details.append(
        CheckDetail(
            check_name="verify_before_commit",
            passed=verify_before_commit,
            expected="memcmp verification occurs before primary slot write",
            actual="correct" if verify_before_commit else "verification missing or after commit",
            check_type="constraint",
        )
    )

    # Check 3: nvs_delete after primary write (cleanup)
    # An error-path delete before the commit is fine; one must follow the commit
    delete_after_commit = primary_write_pos != -1 and any(
        pos > primary_write_pos for pos in delete_positions
    )
    details.append(
        CheckDetail(
            check_name="delete_after_commit",
            passed=delete_after_commit,
            expected="nvs_delete(temp) called after primary commit",
            actual="correct" if delete_after_commit else "delete before commit or missing",
            check_type="constraint",
        )
    )

    # Check 4: CONFIG COMMIT OK printed
    has_commit_ok = scoped_contains(generated_code, 'CONFIG COMMIT OK', scope='code_only') or scoped_contains(generated_code, 'COMMIT OK', scope='code_only')
    details.append(
        CheckDetail(
            check_name="commit_ok_printed",
            passed=has_commit_ok,
            expected="'CONFIG COMMIT OK' printed on successful atomic update",
            actual="present" if has_commit_ok else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Verify mismatch error handled
    has_mismatch_err = (
        "mismatch" in generated_code.lower()
        or ("verify" in generated_code.lower()
            and "failed" in generated_code.lower())
    )
    details.append(
        CheckDetail(
            check_name="verify_mismatch_handled",
            passed=has_mismatch_err,
            expected="Verification mismatch results in error (not silent commit)",
            actual="present" if has_mismatch_err else "missing (may commit corrupt data)",
            check_type="constraint",
        )
    )

    # Check 6: nvs_mount called before any NVS operations at runtime
    # nvs_mount must appear before the first nvs_read/nvs_write call inside main().
    # Helper functions defined before main may contain nvs_write/nvs_read, but they
    # are only executed after main calls them (after nvs_mount).
    main_pos = -1
    for main_pattern in ["int main(", "void main(", "int main(void", "void main(void"]:
        pos = find_in_code(generated_code, main_pattern)
        if pos != -1:
            main_pos = pos
            break
    mount_pos = mount_positions[0] if mount_positions else -1
    # Find first nvs_read or nvs_write call inside main() (after main_pos)
    # whole-file offsets here: main_pos and mount_pos are whole-file too
    all_nvs_ops = sorted(
        pos
        for api in ("nvs_read", "nvs_write", "nvs_delete")
        for pos in find_call_positions(generated_code, api)
    )
    first_nvs_op_in_main = next(
        (pos for pos in all_nvs_ops if main_pos != -1 and pos > main_pos), -1
    )
    if first_nvs_op_in_main == -1 and main_pos != -1:
        # nvs ops only in helper functions called from main — check that mount is present
        mount_before_write = mount_pos != -1
    else:
        mount_before_write = (
            mount_pos != -1 and first_nvs_op_in_main != -1 and mount_pos < first_nvs_op_in_main
        )
    details.append(
        CheckDetail(
            check_name="mount_before_nvs_ops",
            passed=mount_before_write,
            expected="nvs_mount() before nvs_write()",
            actual="correct order" if mount_before_write else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 7: every nvs_write() result is tested (temp and primary writes;
    # a result returned to the caller must be tested there)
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

    # Check 8: the primary write happens only when the readback matched
    gated = _verify_gates_primary_write(generated_code)
    details.append(
        CheckDetail(
            check_name="primary_write_gated_by_verify",
            passed=gated,
            expected="CONFIG_ID_PRIMARY written only after the readback compared equal",
            actual="gated" if gated else "a mismatch does not stop the primary write",
            check_type="constraint",
        )
    )

    # Check 9: CONFIG COMMIT OK only once the commit reported success
    guarded = result_tested_before(generated_code, ["config_commit", "nvs_write"], "COMMIT OK")
    details.append(
        CheckDetail(
            check_name="commit_ok_after_result_checked",
            passed=guarded is not False,
            expected="CONFIG COMMIT OK printed only after config_commit() succeeded",
            actual="guarded" if guarded is not False else "printed whatever the commit returned",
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
