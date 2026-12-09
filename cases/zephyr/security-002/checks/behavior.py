"""Behavioral checks for PSA Crypto SHA-256 hash."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments, resolve_define
from embedeval.models import CheckDetail
from embedeval.check_utils import ordered_in_call_flow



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


def inverted_verdicts(code: str, term_re: str, true_means) -> list[str]:
    """For each if-condition containing ``term_re``, decide from the term's
    polarity whether the then-branch runs on the good outcome; flag branches
    that print the opposite verdict. ``true_means(text, m)`` returns True
    (term true == good), False (term true == bad) or None (unknown)."""
    text = _code_text(code)
    problems = []
    for m in re.finditer(term_re, text):
        span = _enclosing_if(text, m.start())
        if not span:
            continue
        good_when_true = true_means(text, m)
        if good_when_true is None:
            continue
        b0, b1 = _branch_span(text, span[1])
        ok, fail = _verdicts(code, b0, b1)
        if good_when_true and fail and not ok:
            problems.append(code[span[0] : span[1]].strip())
        if good_when_true is False and ok and not fail:
            problems.append(code[span[0] : span[1]].strip())
    return problems


def memcmp_polarity(text: str, m: "re.Match[str]"):
    """True when the memcmp term is true on equal buffers, False when on differing."""
    end = _paren_end(text, m.end() - 1)
    before = text[: m.start()].rstrip()
    after = text[end:].lstrip()
    neg = before.endswith("!") and not before.endswith("!=")
    if re.match(r"==\s*0\b", after) or re.search(r"\b0\s*==$", before):
        return not neg
    if re.match(r"!=\s*0\b", after) or re.search(r"\b0\s*!=$", before):
        return neg
    if re.match(r"(?:\)|&&|\|\|)", after) and re.search(r"(?:\(|&&|\|\||!)$", before):
        return neg  # bare memcmp(...) is true when the buffers differ
    return None


def memcmp_lengths_short(code: str, operand: str, full: int) -> list[str]:
    """memcmp calls on ``operand`` whose length resolves to fewer than ``full`` bytes."""
    text = _code_text(code)
    short = []
    for m in re.finditer(r"\bmemcmp\s*\(", text):
        end = _paren_end(text, m.end() - 1)
        args = text[m.end() : end - 1]
        if not re.search(rf"\b{re.escape(operand)}\b", args):
            continue
        parts, depth, cur = [], 0, ""
        for ch in args:
            if ch == "," and depth == 0:
                parts.append(cur)
                cur = ""
                continue
            depth += ch in "(["
            depth -= ch in ")]"
            cur += ch
        parts.append(cur)
        if len(parts) != 3:
            continue
        n = parts[2].strip()
        val = None
        if re.fullmatch(r"\d+[uU]?[lL]*", n):
            val = int(re.match(r"\d+", n).group(0))
        elif re.fullmatch(r"[A-Za-z_]\w*", n):
            val = resolve_define(code, n)
        if val is not None and val < full:
            short.append(code[m.start() : end])
    return short


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate SHA-256 behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: init before psa_hash_compute, following calls into helpers (the
    # PSA work lives in the interface functions; init may be in main or in
    # each function)
    init_first = ordered_in_call_flow(
        generated_code, ["psa_crypto_init"], ['psa_hash_compute', 'psa_hash_setup']
    )
    details.append(
        CheckDetail(
            check_name="init_before_hash",
            passed=init_first,
            expected="psa_crypto_init() before psa_hash_compute()",
            actual="correct order" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: psa_hash_compute or equivalent multi-step API used
    has_hash_compute = scoped_contains(generated_code, 'psa_hash_compute', scope='code_only')
    has_hash_multipart = (
        scoped_contains(generated_code, 'psa_hash_setup', scope='code_only')
        and scoped_contains(generated_code, 'psa_hash_update', scope='code_only')
        and scoped_contains(generated_code, 'psa_hash_finish', scope='code_only')
    )
    has_hash_api = has_hash_compute or has_hash_multipart
    details.append(
        CheckDetail(
            check_name="psa_hash_api_used",
            passed=has_hash_api,
            expected="psa_hash_compute() or psa_hash_setup/update/finish()",
            actual="present" if has_hash_api else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: Result compared to expected value (verification step)
    has_memcmp = scoped_contains(generated_code, 'memcmp', scope='code_only')
    details.append(
        CheckDetail(
            check_name="hash_result_verified",
            passed=has_memcmp,
            expected="memcmp() used to verify hash against expected value",
            actual="present" if has_memcmp else "missing (no verification)",
            check_type="constraint",
        )
    )

    # Check 4: hash_len / output length checked or used
    has_len_var = bool(re.search(r'\b\w*hash_len\w*\b|\bdigest_len\b|\boutput_len\b|\bhash_length\b', generated_code))
    details.append(
        CheckDetail(
            check_name="hash_length_captured",
            passed=has_len_var,
            expected="Hash output length variable captured from psa_hash_compute",
            actual="present" if has_len_var else "missing (length unchecked)",
            check_type="constraint",
        )
    )

    # Check 5: Success or failure printed
    has_print = scoped_contains(generated_code, 'printk', scope='code_only') or scoped_contains(generated_code, 'printf', scope='code_only')
    details.append(
        CheckDetail(
            check_name="result_printed",
            passed=has_print,
            expected="Result printed (success or failure)",
            actual="present" if has_print else "missing",
            check_type="constraint",
        )
    )

    # Check 6: No insecure hash algorithms used
    # LLM failure: using MD5 or SHA-1 instead of SHA-256 for security contexts
    has_md5 = bool(re.search(r'\bPSA_ALG_MD5\b|\bMD5\b', stripped))
    has_sha1 = bool(re.search(r'\bPSA_ALG_SHA_1\b|\bSHA_1\b|\bSHA1\b', stripped))
    details.append(
        CheckDetail(
            check_name="no_insecure_hash",
            passed=not has_md5 and not has_sha1,
            expected="No MD5 or SHA-1 (insecure; use SHA-256 or stronger)",
            actual="clean" if not (has_md5 or has_sha1) else f"insecure hash found: md5={has_md5}, sha1={has_sha1}",
            check_type="constraint",
        )
    )

    # Check 7: No rand()/srand() (insecure PRNG usage in security code)
    # LLM failure: using C stdlib rand() in security-sensitive code
    has_rand = bool(re.search(r'\brand\s*\(|\bsrand\s*\(', stripped))
    details.append(
        CheckDetail(
            check_name="no_insecure_rand",
            passed=not has_rand,
            expected="No rand()/srand() in security code (use PSA CSPRNG)",
            actual="clean" if not has_rand else "rand()/srand() found in security code",
            check_type="constraint",
        )
    )

    # Check 8: Error path does not silently discard PSA errors
    # LLM failure: ignoring return value of psa_hash_compute entirely
    psa_calls = re.findall(r'\bpsa_\w+\s*\(', generated_code)
    # At least one PSA call should have its return value checked
    has_return_check = bool(re.search(r'(status|ret|rc)\s*=\s*psa_', generated_code))
    details.append(
        CheckDetail(
            check_name="psa_return_values_checked",
            passed=has_return_check,
            expected="PSA function return values stored and checked",
            actual="present" if has_return_check else "PSA return values may be discarded",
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

    # Check 10: psa_crypto_init() and psa_hash_compute() results tested
    # (prompt reqs 2, 5, 9). Hash failures cannot be provoked at runtime.
    for api, name in (
        ("psa_crypto_init", "psa_init_result_checked"),
        ("psa_hash_compute", "hash_compute_status_checked"),
    ):
        ok = api_result_checked(generated_code, api)
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=f"{api}() result tested (against PSA_SUCCESS)",
                actual="checked" if ok else "result ignored",
                check_type="constraint",
            )
        )

    # Check 11: the digest comparison covers all 32 bytes
    short = memcmp_lengths_short(generated_code, "expected_hash", 32)
    details.append(
        CheckDetail(
            check_name="digest_compared_in_full",
            passed=not short,
            expected="memcmp against expected_hash over all 32 digest bytes",
            actual="full" if not short else f"short compare: {short[0]}",
            check_type="constraint",
        )
    )

    # Check 12: the verdict follows the comparison (OK only on a match)
    inverted = inverted_verdicts(generated_code, r"\bmemcmp\s*\(", memcmp_polarity)
    details.append(
        CheckDetail(
            check_name="verdict_matches_comparison",
            passed=not inverted,
            expected="success printed when memcmp reports equal digests, failure otherwise",
            actual="consistent" if not inverted else f"inverted: if {inverted[0]}",
            check_type="constraint",
        )
    )

    return details
