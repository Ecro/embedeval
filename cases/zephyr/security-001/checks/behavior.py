"""Behavioral checks for PSA Crypto AES."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments, function_bodies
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


_BUF_COMPARE = re.compile(
    r"\b\w*(?:memcmp|bcmp|_equal|_compare|_cmp)\w*\s*\("
    r"|\[[^\]\n]+\]\s*[!=]=\s*[\w.\->]+\s*\["
    r"|\[[^\]\n]+\]\s*\^\s*[\w.\->]+\s*\["
)


def main_compares_buffers(code: str, skip: set[str]) -> bool:
    return any(_BUF_COMPARE.search(_code_text(b)) for b in _bodies_from(code, "main", skip))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PSA Crypto behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: init before import, following calls into helpers (the key
    # import lives in the encrypt/decrypt functions, init in main)
    init_first = ordered_in_call_flow(
        generated_code, ["psa_crypto_init"], ["psa_import_key"]
    )
    details.append(
        CheckDetail(
            check_name="init_before_import",
            passed=init_first,
            expected="psa_crypto_init() before psa_import_key()",
            actual="correct" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Key type is AES
    has_aes = scoped_contains(generated_code, 'PSA_KEY_TYPE_AES', scope='code_only')
    details.append(
        CheckDetail(
            check_name="key_type_aes",
            passed=has_aes,
            expected="PSA_KEY_TYPE_AES used",
            actual="present" if has_aes else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: Key destroyed after use (resource cleanup)
    has_destroy = scoped_contains(generated_code, 'psa_destroy_key', scope='code_only')
    details.append(
        CheckDetail(
            check_name="key_destroyed",
            passed=has_destroy,
            expected="psa_destroy_key() called after use",
            actual="present" if has_destroy else "missing (key leaked)",
            check_type="constraint",
        )
    )

    # Check 4: Both encrypt AND decrypt present (round-trip)
    has_enc = scoped_contains(generated_code, 'psa_cipher_encrypt', scope='code_only')
    has_dec = scoped_contains(generated_code, 'psa_cipher_decrypt', scope='code_only')
    details.append(
        CheckDetail(
            check_name="encrypt_decrypt_roundtrip",
            passed=has_enc and has_dec,
            expected="Both encrypt and decrypt for verification",
            actual=f"encrypt={has_enc}, decrypt={has_dec}",
            check_type="constraint",
        )
    )

    # Check 5: PSA_SUCCESS checked (not just != 0)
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

    # Check 6: Usage flags include both ENCRYPT and DECRYPT
    has_enc_flag = scoped_contains(generated_code, 'PSA_KEY_USAGE_ENCRYPT', scope='code_only')
    has_dec_flag = scoped_contains(generated_code, 'PSA_KEY_USAGE_DECRYPT', scope='code_only')
    details.append(
        CheckDetail(
            check_name="usage_flags_both_directions",
            passed=has_enc_flag and has_dec_flag,
            expected="Key usage allows both ENCRYPT and DECRYPT",
            actual=f"enc={has_enc_flag}, dec={has_dec_flag}",
            check_type="constraint",
        )
    )

    # Key destruction on error paths is graded at L2 by the hidden Ztest
    # suite: it runs more failing operations than PSA has key slots, so a key
    # leaked on any path exhausts them. The block scan that stood here
    # rejected the goto-cleanup idiom.

    # Check 8: No insecure cipher modes — no ECB mode
    # LLM failure: using PSA_ALG_ECB which is not semantically secure for general use
    has_plain_ecb = bool(re.search(r"\bPSA_ALG_ECB\b(?!_NO_PADDING)", stripped))
    details.append(
        CheckDetail(
            check_name="no_ecb_mode",
            passed=not has_plain_ecb,
            expected="No PSA_ALG_ECB mode (semantically insecure)",
            actual="clean" if not has_plain_ecb else "PSA_ALG_ECB found (insecure block mode)",
            check_type="constraint",
        )
    )

    # Check 9: No OpenSSL/cross-platform crypto APIs
    # LLM failure: mixing in SSL_CTX_*, EVP_*, AES_encrypt() from OpenSSL
    cross_platform = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "POSIX"])
    openssl_apis = ["SSL_CTX_", "EVP_", "AES_encrypt", "AES_decrypt", "RAND_bytes"]
    has_openssl = any(api in generated_code for api in openssl_apis)
    details.append(
        CheckDetail(
            check_name="no_openssl_apis",
            passed=not has_openssl and len(cross_platform) == 0,
            expected="No OpenSSL/cross-platform crypto APIs (use PSA Crypto only)",
            actual="clean" if not has_openssl else "OpenSSL APIs found",
            check_type="constraint",
        )
    )

    # Check 10: psa_crypto_init() result tested (prompt req 2). Every other
    # PSA call is behind it; an unchecked init runs on an unusable library.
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

    # Check 11: main() verifies the round trip (prompt req 5): a buffer
    # comparison in main or a helper it calls, not just a length test.
    compares = main_compares_buffers(
        generated_code, {"aes256_cbc_encrypt", "aes256_cbc_decrypt"}
    )
    details.append(
        CheckDetail(
            check_name="decrypted_compared_to_plaintext",
            passed=compares,
            expected="main() compares the decrypted data with the plaintext (memcmp or byte loop)",
            actual="compared" if compares else "success reported without comparing the data",
            check_type="constraint",
        )
    )

    return details
