"""Behavioral checks for PSA HKDF key derivation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments, function_bodies
from embedeval.models import CheckDetail
from embedeval.check_utils import find_in_code


def _extract_psa_error_blocks(code: str) -> list[str]:
    """Extract PSA-style error blocks: if (status != PSA_SUCCESS) { ... }"""
    blocks = []
    for match in re.finditer(
        r"if\s*\([^)]*(?:PSA_SUCCESS|!=\s*0|<\s*0)[^)]*\)\s*\{",
        code,
    ):
        start = match.end()
        depth = 1
        for i in range(start, len(code)):
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
            if depth == 0:
                blocks.append(code[start:i])
                break
    return blocks



# --- result / verdict analysis (comments and strings blanked, offsets kept) ---


_PRINT_CALL = re.compile(
    r"(?:printk|printf|puts|snprintf|sprintf|fprintf|LOG_\w+|shell_\w+)$"
)


def _code_text(code: str) -> str:
    """Comments and string contents blanked; every offset preserved."""
    text = blank_comments(code)

    def _blank(m: "re.Match[str]") -> str:
        s = m.group(0)
        return s[0] + " " * (len(s) - 2) + s[-1]

    text = re.sub(r'"(?:[^"\\\n]|\\.)*"', _blank, text)
    return re.sub(r"'(?:[^'\\\n]|\\.)*'", _blank, text)


def _stmt_span(text: str, pos: int) -> tuple[int, int]:
    start = max(text.rfind(c, 0, pos) for c in ";{}") + 1
    ends = [i for i in (text.find(";", pos), text.find("{", pos)) if i != -1]
    return start, (min(ends) if ends else len(text))


def _paren_end(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _scope_end(text: str, pos: int) -> int:
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth < 0:
                return i
    return len(text)


def _used_as_check(text: str, pos: int, end: int) -> bool:
    """Is the expression text[pos:end] tested, returned or handed to a checker?"""
    s, e = _stmt_span(text, pos)
    raw = text[s:e]
    off = s + len(raw) - len(raw.lstrip())  # offset of stmt in text
    stmt = raw.strip()
    if re.match(r"(?:else\s+)?(?:if|while|switch|return|for)\b", stmt):
        return True
    before = text[s:pos].rstrip()
    after = text[end:e].lstrip()
    if re.search(r"(?:[!=<>]=|[<>]|&&|\|\||!|\?|:)$", before):
        return True
    if re.match(r"(?:[!=<>]=|<(?!<)|>(?!>)|&&|\|\||\?)", after):
        return True
    call = re.match(r"(?:[\w.\->\[\]]+\s*=\s*)?(\w+)\s*\(", stmt)
    if call and not _PRINT_CALL.match(call.group(1)) and call.group(1) != "void":
        # handed to a helper/macro (CHECK(status), handle_err(...)), or
        # copied into another result variable
        if off + call.start(1) < pos:
            return True
    if re.match(r"[\w.\->]+\s*=(?!=)", stmt) and off + stmt.find("=") < pos:
        return True  # copied into another variable that carries the result
    return False


def api_result_checked(code: str, api: str) -> bool:
    """Every call of ``api`` has its result tested (directly or via the variable
    it is assigned to, before that variable is overwritten)."""
    text = _code_text(code)
    sites = [m for m in re.finditer(rf"\b{re.escape(api)}\s*\(", text)]
    if not sites:
        return True  # absence is graded by other checks
    for m in sites:
        call_end = _paren_end(text, m.end() - 1)
        s, _ = _stmt_span(text, m.start())
        prefix = text[s : m.start()].rstrip()
        assign = re.search(r"([A-Za-z_]\w*(?:(?:\.|->)\w+)*)\s*(?<![=!<>])=$", prefix)
        if assign and not re.match(r"(?:else\s+)?(?:if|while|return)\b", text[s:].strip()):
            var = assign.group(1)
            limit = _scope_end(text, call_end)
            ok = False
            for u in re.finditer(rf"(?<![\w.>]){re.escape(var)}\b", text[call_end:limit]):
                upos = call_end + u.start()
                uend = call_end + u.end()
                if re.match(r"\s*=(?!=)", text[uend:]):
                    break  # overwritten before any check
                if _used_as_check(text, upos, uend):
                    ok = True
                    break
            if not ok:
                return False
        elif not _used_as_check(text, m.start(), call_end):
            return False
    return True


def _branch_span(text: str, cond_end: int) -> tuple[int, int]:
    """Span of the statement/block that follows an if-condition."""
    i = cond_end
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        depth = 0
        for j in range(i, len(text)):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return i, j
    semi = text.find(";", i)
    return i, (semi if semi != -1 else len(text))


_KD_ACTIVE = re.compile(
    r"\bpsa_key_derivation_(input_bytes|input_key|input_integer|output_bytes|"
    r"output_key|set_capacity|key_agreement|verify_bytes|verify_key)\s*\("
)


def kd_error_exits_without_abort(code: str) -> list[str]:
    """Early returns taken after a derivation step failed, with the operation
    still active and neither aborted nor routed to a cleanup label."""
    text = _code_text(code)
    problems = []
    for name, _ in function_bodies(code):
        sig = re.search(rf"\b{re.escape(name)}\s*\([^;{{]*?\)\s*\{{", text)
        if not sig:
            continue
        b_start = sig.end()
        b_end = _scope_end(text, b_start)
        body = text[b_start:b_end]
        if "psa_key_derivation_setup" not in body:
            continue
        for m in re.finditer(r"\bif\s*\(", body):
            cond_end = _paren_end(body, m.end() - 1)
            b0, b1 = _branch_span(body, cond_end)
            block = body[b0 : b1 + 1]
            if not re.search(r"\breturn\b", block):
                continue
            if re.search(r"\bpsa_key_derivation_abort\s*\(|\bgoto\b|\bbreak\b", block):
                continue
            steps = re.findall(
                r"\bpsa_key_derivation_(\w+)\s*\(", body[: m.start()]
            )
            if steps and _KD_ACTIVE.match("psa_key_derivation_" + steps[-1] + "("):
                problems.append(code[b_start + m.start() : b_start + cond_end].strip())
    return problems


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate HKDF key derivation ordering and behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: Correct HKDF input ordering: SALT before SECRET before INFO
    # LLM failure: wrong order causes PSA_ERROR_BAD_STATE at runtime
    salt_pos = find_in_code(generated_code, "PSA_KEY_DERIVATION_INPUT_SALT")
    secret_pos = find_in_code(generated_code, "PSA_KEY_DERIVATION_INPUT_SECRET")
    info_pos = find_in_code(generated_code, "PSA_KEY_DERIVATION_INPUT_INFO")
    correct_order = (
        salt_pos != -1 and secret_pos != -1 and info_pos != -1
        and salt_pos < secret_pos < info_pos
    )
    details.append(
        CheckDetail(
            check_name="hkdf_input_order_correct",
            passed=correct_order,
            expected="SALT -> SECRET -> INFO input order",
            actual="correct" if correct_order else "wrong order or missing steps",
            check_type="constraint",
        )
    )

    # Check 2: psa_key_derivation_output_bytes called (actual key extraction)
    has_output = scoped_contains(generated_code, 'psa_key_derivation_output_bytes', scope='code_only')
    details.append(
        CheckDetail(
            check_name="output_bytes_called",
            passed=has_output,
            expected="psa_key_derivation_output_bytes() called",
            actual="present" if has_output else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: setup called before inputs (operation initialized)
    setup_pos = find_in_code(generated_code, "psa_key_derivation_setup")
    details.append(
        CheckDetail(
            check_name="setup_before_inputs",
            passed=setup_pos != -1 and salt_pos != -1 and setup_pos < salt_pos,
            expected="psa_key_derivation_setup() before input steps",
            actual="correct" if (setup_pos != -1 and salt_pos != -1 and setup_pos < salt_pos) else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 4: output_bytes appears before the FINAL abort call
    output_pos = find_in_code(generated_code, "psa_key_derivation_output_bytes")
    last_abort_pos = generated_code.rfind("psa_key_derivation_abort")
    details.append(
        CheckDetail(
            check_name="output_before_final_abort",
            passed=output_pos != -1 and last_abort_pos != -1 and output_pos < last_abort_pos,
            expected="psa_key_derivation_output_bytes() before final psa_key_derivation_abort()",
            actual="correct" if (output_pos != -1 and last_abort_pos != -1 and output_pos < last_abort_pos) else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 5: PSA_SUCCESS checked
    has_psa_success = scoped_contains(generated_code, 'PSA_SUCCESS', scope='code_only')
    details.append(
        CheckDetail(
            check_name="psa_success_checked",
            passed=has_psa_success,
            expected="PSA_SUCCESS used for return value checks",
            actual="present" if has_psa_success else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: Derived key output buffer declared (at least 16 bytes)
    sizes = [int(x) for x in re.findall(r"\b(\d+)\b", generated_code)]
    has_adequate_key = (
        any(s >= 16 for s in sizes)
        or scoped_contains(generated_code, 'DERIVED_KEY_SIZE', scope='code_only')
        or scoped_contains(generated_code, 'KEY_LEN', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="derived_key_buffer_adequate",
            passed=has_adequate_key,
            expected="Derived key output buffer >= 16 bytes",
            actual="adequate" if has_adequate_key else "buffer may be too small",
            check_type="constraint",
        )
    )

    # Check 7: Abort called in error paths (no operation leak)
    # LLM failure: returning early on error without aborting the derivation operation
    error_blocks = _extract_psa_error_blocks(generated_code)
    error_blocks_abort = any("psa_key_derivation_abort" in block for block in error_blocks)
    details.append(
        CheckDetail(
            check_name="abort_in_error_paths",
            passed=error_blocks_abort,
            expected="psa_key_derivation_abort() in error paths (no operation leak)",
            actual="abort in error paths" if error_blocks_abort else "derivation operation may leak on error",
            check_type="constraint",
        )
    )

    # Check 8: No rand()/srand() in key derivation code
    has_rand = bool(re.search(r"\brand\s*\(|\bsrand\s*\(", stripped))
    details.append(
        CheckDetail(
            check_name="no_insecure_rand",
            passed=not has_rand,
            expected="No rand()/srand() in key derivation code",
            actual="clean" if not has_rand else "rand()/srand() found — insecure",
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

    # Check 10: psa_crypto_init() result tested (prompt req 2)
    init_checked = api_result_checked(generated_code, "psa_crypto_init")
    details.append(
        CheckDetail(
            check_name="psa_init_result_checked",
            passed=init_checked,
            expected="psa_crypto_init() result tested (against PSA_SUCCESS)",
            actual="checked" if init_checked else "result ignored",
            check_type="constraint",
        )
    )

    # Check 11: every early return after a failed input/output step aborts the
    # operation (directly, or via goto/break to cleanup). Input failures cannot
    # be provoked at runtime; output failures and the success path are tested
    # by the hidden suite.
    leaks = kd_error_exits_without_abort(generated_code)
    details.append(
        CheckDetail(
            check_name="abort_on_every_error_exit",
            passed=not leaks,
            expected="psa_key_derivation_abort() on every error return after setup",
            actual="all abort" if not leaks else f"returns without abort after: {leaks[0]}",
            check_type="constraint",
        )
    )

    return details
