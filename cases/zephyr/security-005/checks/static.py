"""Static analysis checks for PSA Protected Storage."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import scoped_contains, strip_comments


def _resolve_uid(code: str, expr: str, depth: int = 4) -> int | None:
    """Integer value of a UID argument: literal, cast, #define or const."""
    expr = expr.strip()
    while True:  # drop outer parens and casts: ((psa_storage_uid_t)42U)
        stripped = re.sub(r"^\(\s*(?:const\s+)?\w+(?:\s+\w+)?\s*\)\s*", "", expr)
        if stripped.startswith("(") and stripped.endswith(")"):
            stripped = stripped[1:-1].strip()
        if stripped == expr:
            break
        expr = stripped
    m = re.fullmatch(r"(0[xX][0-9a-fA-F]+|\d+)[uUlL]*", expr)
    if m:
        digits = m.group(1)
        return int(digits, 16) if digits[:2] in ("0x", "0X") else int(digits, 8 if digits[0] == "0" else 10)
    if depth == 0 or not re.fullmatch(r"[A-Za-z_]\w*", expr):
        return None
    d = re.search(rf"#define\s+{expr}\s+(.+)", code)
    if d:
        return _resolve_uid(code, d.group(1), depth - 1)
    c = re.search(rf"\bconst\b[^;=(]*\b{expr}\s*=\s*([^;]+);", code)
    if c:
        return _resolve_uid(code, c.group(1), depth - 1)
    return None


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate PSA Protected Storage code structure."""
    details: list[CheckDetail] = []

    # Check 1: psa/protected_storage.h included
    has_ps_h = scoped_contains(generated_code, 'psa/protected_storage.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="protected_storage_header",
            passed=has_ps_h,
            expected="psa/protected_storage.h included",
            actual="present" if has_ps_h else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: psa_crypto_init called (LLM failure: skips init for PS-only code)
    has_init = scoped_contains(generated_code, 'psa_crypto_init', scope='code_only')
    details.append(
        CheckDetail(
            check_name="psa_crypto_init_called",
            passed=has_init,
            expected="psa_crypto_init() called",
            actual="present" if has_init else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: psa_ps_set called
    has_ps_set = scoped_contains(generated_code, 'psa_ps_set', scope='code_only')
    details.append(
        CheckDetail(
            check_name="psa_ps_set_called",
            passed=has_ps_set,
            expected="psa_ps_set() called",
            actual="present" if has_ps_set else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: psa_ps_get called
    has_ps_get = scoped_contains(generated_code, 'psa_ps_get', scope='code_only')
    details.append(
        CheckDetail(
            check_name="psa_ps_get_called",
            passed=has_ps_get,
            expected="psa_ps_get() called",
            actual="present" if has_ps_get else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: UID is not 0 (UID 0 is reserved — LLM failure: uses 0)
    # Resolve the first argument of every psa_ps_* call and of the required
    # secret_store/secret_load wrappers: a literal, a #define or a const
    # (`#define SECRET_UID ((psa_storage_uid_t)0U)` must fail too). Arguments
    # that do not resolve (the wrappers' own `uid` parameter) are skipped.
    code = strip_comments(generated_code)
    uids = [
        _resolve_uid(code, m.group(1))
        for m in re.finditer(
            r"\b(?:psa_ps_set|psa_ps_get|psa_ps_get_info|psa_ps_remove|psa_ps_create"
            r"|secret_store|secret_load)\s*\(\s*([^,;]+?)\s*,",
            code,
        )
    ]
    has_uid_zero = 0 in uids
    details.append(
        CheckDetail(
            check_name="uid_not_zero",
            passed=not has_uid_zero,
            expected="UID != 0 (UID 0 is reserved)",
            actual="UID is 0 (reserved!)" if has_uid_zero else "UID appears non-zero",
            check_type="constraint",
        )
    )

    # Check 6: PSA_SUCCESS checked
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

    return details
