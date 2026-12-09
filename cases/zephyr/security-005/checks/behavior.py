"""Behavioral checks for PSA Protected Storage."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments, function_bodies
from embedeval.models import CheckDetail
from embedeval.check_utils import find_in_code, ordered_in_call_flow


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


def _bodies_from(code: str, root: str, skip: set[str]) -> list[str]:
    """Body of ``root`` plus the bodies of the functions it calls (one level)."""
    bodies = dict(function_bodies(code))
    if root not in bodies:
        return []
    out = [bodies[root]]
    for name, body in bodies.items():
        if name != root and name not in skip and re.search(rf"\b{name}\s*\(", bodies[root]):
            out.append(body)
    return out


def out_len_compared(code: str, func: str) -> bool | None:
    """After main's call ``func(..., &len)``, is ``len`` compared to something?
    None when no such call is found."""
    for body in _bodies_from(code, "main", {func}):
        text = _code_text(body)
        for m in re.finditer(rf"\b{re.escape(func)}\s*\(", text):
            end = _paren_end(text, m.end() - 1)
            last = re.search(r"&\s*([A-Za-z_]\w*)\s*\)$", text[m.start() : end])
            if not last:
                continue
            var = re.escape(last.group(1))
            rest = text[end:]
            return bool(
                re.search(rf"\b{var}\b\s*(?:[!=]=|[<>]=?)|(?:[!=]=|[<>]=?)\s*{var}\b", rest)
            )
    return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PSA Protected Storage behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: init before psa_ps_set, following calls into helpers (the PSA
    # work lives in the interface function; init may be in main)
    init_first = ordered_in_call_flow(generated_code, ["psa_crypto_init"], ["psa_ps_set"])
    details.append(
        CheckDetail(
            check_name="init_before_ps_set",
            passed=init_first,
            expected="psa_crypto_init() before psa_ps_set()",
            actual="correct order" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: ps_set before ps_get (must store before retrieve), following
    # calls into the store/load helpers
    set_first = ordered_in_call_flow(generated_code, ["psa_ps_set"], ["psa_ps_get"])
    details.append(
        CheckDetail(
            check_name="ps_set_before_ps_get",
            passed=set_first,
            expected="psa_ps_set() before psa_ps_get()",
            actual="correct order" if set_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 3: actual_length variable captured from psa_ps_get
    # LLM failure: no size output variable, can't detect truncation
    has_actual_len = bool(
        re.search(r'\b\w*(actual|out|result)\w*_len\w*\b|\bactual_length\b|\bout_len\b', generated_code)
        or re.search(r'psa_ps_get\s*\([^)]*&', generated_code)
    )
    details.append(
        CheckDetail(
            check_name="actual_length_captured",
            passed=has_actual_len,
            expected="actual_length output parameter captured from psa_ps_get",
            actual="present" if has_actual_len else "missing (buffer overrun risk)",
            check_type="constraint",
        )
    )

    # Check 4: Retrieved data verified against original (memcmp)
    has_memcmp = scoped_contains(generated_code, 'memcmp', scope='code_only')
    details.append(
        CheckDetail(
            check_name="data_verified_after_get",
            passed=has_memcmp,
            expected="memcmp() verifies retrieved data matches stored data",
            actual="present" if has_memcmp else "missing (no data integrity check)",
            check_type="constraint",
        )
    )

    # Check 5: Result printed
    has_print = scoped_contains(generated_code, 'printk', scope='code_only') or scoped_contains(generated_code, 'printf', scope='code_only')
    details.append(
        CheckDetail(
            check_name="result_printed",
            passed=has_print,
            expected="Result printed (PS OK / PS FAILED)",
            actual="present" if has_print else "missing",
            check_type="constraint",
        )
    )

    # Check 6: PSA_STORAGE_FLAG_NONE used (or a valid flag constant)
    has_storage_flag = (
        scoped_contains(generated_code, 'PSA_STORAGE_FLAG_NONE', scope='code_only')
        or scoped_contains(generated_code, 'PSA_STORAGE_FLAG_', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="storage_flag_specified",
            passed=has_storage_flag,
            expected="PSA_STORAGE_FLAG_NONE or valid flag in psa_ps_set",
            actual="present" if has_storage_flag else "missing (0 used as flag?)",
            check_type="constraint",
        )
    )

    # Check 7: Error path handles failures — returns early on failure
    # LLM failure: ignoring psa_ps_set failure and proceeding to psa_ps_get
    error_blocks = _extract_psa_error_blocks(generated_code)
    has_error_handling = len(error_blocks) > 0 and any(
        "return" in block for block in error_blocks
    )
    details.append(
        CheckDetail(
            check_name="error_paths_return_early",
            passed=has_error_handling,
            expected="Error paths return early on psa_ps_set/get failure",
            actual="present" if has_error_handling else "missing (may continue after failure)",
            check_type="constraint",
        )
    )

    # Check 8: No rand()/srand() in storage security code
    has_rand = bool(re.search(r'\brand\s*\(|\bsrand\s*\(', stripped))
    details.append(
        CheckDetail(
            check_name="no_insecure_rand",
            passed=not has_rand,
            expected="No rand()/srand() in security storage code",
            actual="clean" if not has_rand else "rand()/srand() found",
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

    # Check 10: psa_crypto_init() result tested (prompt reqs 2, 10)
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

    # Check 11: main() verifies the retrieved length (prompt req 8)
    len_checked = out_len_compared(generated_code, "secret_load")
    details.append(
        CheckDetail(
            check_name="retrieved_length_verified",
            passed=len_checked is not False,
            expected="length returned by secret_load() compared with the original",
            actual="compared" if len_checked is not False else "retrieved length never compared",
            check_type="constraint",
        )
    )

    return details
