"""Behavioral checks for PSA Crypto random number generation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import ordered_in_call_flow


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


def _verdicts(code: str, start: int, end: int) -> tuple[bool, bool]:
    """(prints success, prints failure) in code[start:end], by its string literals."""
    lits = re.findall(r'"((?:[^"\\\n]|\\.)*)"', code[start:end])
    fail = any(re.search(r"FAIL|MISMATCH|mismatch|[Ff]ailed|ERROR", s) for s in lits)
    ok = any(
        re.search(r"\bOK\b|[Ss]uccess|PASS|\bmatch", s)
        and not re.search(r"FAIL|MISMATCH|mismatch|[Ff]ailed|ERROR", s)
        for s in lits
    )
    return ok, fail


def _enclosing_if(text: str, pos: int) -> tuple[int, int] | None:
    """(start of condition '(' , end after ')') of the if whose condition holds pos."""
    for m in re.finditer(r"\bif\s*\(", text[:pos]):
        open_idx = m.end() - 1
        close = _paren_end(text, open_idx)
        if open_idx < pos < close:
            best = (open_idx, close)
    return locals().get("best")


def rng_verdict_problems(code: str) -> list[str]:
    """The non-zero health check: the counter must count what the verdict
    assumes, and "OK" must not be printed on a condition that is always true
    or that holds for an all-zero buffer."""
    text = _code_text(code)
    counters = {}
    for m in re.finditer(
        r"\bif\s*\(([^()]*\[[^\]]+\][^()]*)\)\s*\{?\s*"
        r"(?:\+\+\s*([A-Za-z_]\w*)|([A-Za-z_]\w*)\s*(?:\+\+|\+=\s*1\b))",
        text,
    ):
        cond = m.group(1)
        var = m.group(2) or m.group(3)
        if re.search(r"!=\s*0|>\s*0", cond) or re.fullmatch(r"\s*[\w.\->]+\s*\[[^\]]+\]\s*", cond):
            counters[var] = "nonzero"
        elif re.search(r"==\s*0|^\s*!", cond):
            counters[var] = "zero"
    for m in re.finditer(r"([A-Za-z_]\w*)\s*\+=\s*\(?\s*([^;]*\[[^\]]+\][^;]*)\)?\s*;", text):
        cond = m.group(2)
        if re.search(r"!=\s*0", cond):
            counters[m.group(1)] = "nonzero"
        elif re.search(r"==\s*0", cond):
            counters[m.group(1)] = "zero"
    problems = []
    for var, kind in counters.items():

        def means(t, mm, kind=kind):
            after = t[mm.end():].lstrip()
            before = t[: mm.start()].rstrip()
            if re.match(r"(?:>=\s*0\b|>\s*-\s*1\b)", after):
                return "always"
            if re.match(r"(?:>\s*0|!=\s*0|>=\s*1)\b", after) or re.search(r"\b0\s*(?:<|!=)$", before):
                pos = True
            elif re.match(r"(?:==\s*0|<\s*1|<=\s*0)\b", after) or re.search(r"\b0\s*==$", before):
                pos = False
            elif re.match(r"(?:\)|&&|\|\|)", after) and re.search(r"(?:\(|&&|\|\||!)$", before):
                pos = not (before.endswith("!") and not before.endswith("!="))
            else:
                return None  # compared to the buffer size etc.: not judged
            # pos: "counter > 0". Good outcome when counting non-zero bytes.
            return pos if kind == "nonzero" else (False if pos else True)

        problems += _inverted_with_always(code, text, rf"\b{re.escape(var)}\b", means)
    return problems


def _inverted_with_always(code, text, term_re, means):
    out = []
    for m in re.finditer(term_re, text):
        span = _enclosing_if(text, m.start())
        if not span:
            continue
        good = means(text, m)
        if good is None:
            continue
        b0, b1 = _branch_span(text, span[1])
        ok, fail = _verdicts(code, b0, b1)
        if good == "always" and ok:
            out.append(code[span[0] : span[1]].strip())
        elif good is True and fail and not ok:
            out.append(code[span[0] : span[1]].strip())
        elif good is False and ok and not fail:
            out.append(code[span[0] : span[1]].strip())
    return out


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate RNG behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: init before psa_generate_random, following calls into helpers (the
    # PSA work lives in the interface functions; init may be in main or in
    # each function)
    init_first = ordered_in_call_flow(
        generated_code, ["psa_crypto_init"], ['psa_generate_random']
    )
    details.append(
        CheckDetail(
            check_name="init_before_generate",
            passed=init_first,
            expected="psa_crypto_init() before psa_generate_random()",
            actual="correct order" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Buffer initialized to zero before use (proves RNG actually wrote data)
    has_memset_zero = (
        scoped_contains(generated_code, 'memset', scope='code_only') and scoped_contains(generated_code, '0', scope='code_only')
        or scoped_contains(generated_code, '{0}', scope='code_only')
        or scoped_contains(generated_code, '= {0}', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="buffer_zeroed_before_rng",
            passed=has_memset_zero,
            expected="Buffer initialized to zero before psa_generate_random",
            actual="zeroed" if has_memset_zero else "not zeroed (cannot verify RNG output)",
            check_type="constraint",
        )
    )

    # Check 3: Non-zero check performed on result
    has_nonzero_check = bool(
        re.search(r"!=\s*0\b|>\s*0\b", generated_code)
        or "nonzero" in generated_code.lower()
        or "non_zero" in generated_code.lower()
        or "non-zero" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="nonzero_verification",
            passed=has_nonzero_check,
            expected="At least one non-zero byte check on RNG output",
            actual="check found" if has_nonzero_check else "no verification of RNG output",
            check_type="constraint",
        )
    )

    # Check 4: Result printed
    has_print = scoped_contains(generated_code, 'printk', scope='code_only') or scoped_contains(generated_code, 'printf', scope='code_only')
    details.append(
        CheckDetail(
            check_name="result_printed",
            passed=has_print,
            expected="Result printed (RNG OK / RNG FAILED)",
            actual="present" if has_print else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Buffer size is at least 16 bytes (meaningful RNG test)
    sizes = [int(x) for x in re.findall(r"\b(\d+)\b", generated_code)]
    has_adequate_size = any(s >= 16 for s in sizes) or scoped_contains(generated_code, 'RNG_BUF_SIZE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="buffer_size_adequate",
            passed=has_adequate_size,
            expected="RNG buffer >= 16 bytes",
            actual="adequate" if has_adequate_size else "buffer may be too small",
            check_type="constraint",
        )
    )

    # Check 6: No rand()/srand() used (insecure PRNG, not cryptographic)
    # LLM failure: using C stdlib rand() instead of PSA CSPRNG
    has_rand = bool(re.search(r"\brand\s*\(|\bsrand\s*\(", stripped))
    details.append(
        CheckDetail(
            check_name="no_insecure_rand",
            passed=not has_rand,
            expected="No rand()/srand() — use psa_generate_random() for security",
            actual="clean" if not has_rand else "rand()/srand() found — insecure PRNG",
            check_type="constraint",
        )
    )

    # Check 7: PSA return value stored and checked (not silently discarded)
    # LLM failure: calling psa_generate_random without checking return value
    has_return_check = bool(re.search(r"(status|ret|rc)\s*=\s*psa_generate_random", generated_code))
    details.append(
        CheckDetail(
            check_name="rng_return_value_checked",
            passed=has_return_check,
            expected="psa_generate_random() return value stored and checked",
            actual="present" if has_return_check else "return value may be discarded",
            check_type="constraint",
        )
    )

    # Check 8: Error path handled (failure message printed when RNG fails)
    # LLM failure: ignoring psa_generate_random failure, using uninitialized buffer
    error_blocks = _extract_psa_error_blocks(generated_code)
    has_error_print = any(
        "printk" in block or "printf" in block
        for block in error_blocks
    )
    details.append(
        CheckDetail(
            check_name="error_path_handled",
            passed=has_error_print,
            expected="Error path prints failure message when psa_generate_random fails",
            actual="present" if has_error_print else "missing (silent failure on error)",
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

    # Check 11: the all-zero health check decides the verdict (prompt reqs 7, 9):
    # "RNG OK" not on an always-true condition, nor when only zero bytes counted.
    bad_verdict = rng_verdict_problems(generated_code)
    details.append(
        CheckDetail(
            check_name="rng_verdict_follows_nonzero_count",
            passed=not bad_verdict,
            expected="RNG OK only when the non-zero byte count is above zero",
            actual="consistent" if not bad_verdict else f"wrong verdict: if {bad_verdict[0]}",
            check_type="constraint",
        )
    )

    return details
