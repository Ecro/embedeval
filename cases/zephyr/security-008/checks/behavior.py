"""Behavioral checks for HMAC-SHA256 Message Authentication."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    function_bodies,
    scoped_contains,
    strip_comments,
    strip_string_literals,
)
from embedeval.models import CheckDetail
from embedeval.check_utils import find_in_code, ordered_in_call_flow


def _code_view(code: str) -> str:
    """Comments and string literals removed: calls in printk text are not calls."""
    return strip_string_literals(strip_comments(code))


def _result_checked(code: str, api: str) -> bool:
    """True when every call to ``api`` has its result tested.

    Accepts a direct test (``if (api() != PSA_SUCCESS)``, ``if (api())``,
    ``return api();``) or ``st = api(...)`` followed by a test of ``st``
    (if/while/switch, a comparison, or ``return st``) before ``st`` is
    reassigned. ``(void)st;`` is not a test.
    """
    code = _code_view(code)
    sites = list(re.finditer(rf"\b{api}\s*\(", code))
    if not sites:
        return False
    for site in sites:
        before = code[max(0, site.start() - 200): site.start()]
        stmt = re.split(r"[;{}]", before)[-1]
        if re.search(r"\b(?:if|while|switch|return)\b", stmt) or re.search(
            r"[!=<>]=|[<>!]|&&|\|\||\?", stmt
        ):
            continue
        m = re.search(r"\b(\w+)\s*=\s*(?:\([^()]*\)\s*)?$", stmt)
        if not m:
            return False
        var = m.group(1)
        rest = code[site.end():]
        reassign = re.search(rf"\b{var}\s*=[^=]", rest)
        window = rest[: reassign.start()] if reassign else rest
        tested = (
            re.search(rf"\b(?:if|while|switch)\s*\([^;{{]*\b{var}\b", window)
            or re.search(rf"\b{var}\s*[!=]=|[!=]=\s*{var}\b", window)
            or re.search(rf"\breturn\s+\(?\s*{var}\b", window)
        )
        if not tested:
            return False
    return True


def _match_paren(code: str, open_idx: int) -> int:
    """Index just past the ')' matching code[open_idx] == '('."""
    depth = 0
    for i in range(open_idx, len(code)):
        if code[i] == "(":
            depth += 1
        elif code[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(code)


def _statement_span(code: str, start: int) -> int:
    """End index of the statement or brace block starting at ``start``."""
    i = start
    while i < len(code) and code[i].isspace():
        i += 1
    if i < len(code) and code[i] == "{":
        depth = 0
        for j in range(i, len(code)):
            if code[j] == "{":
                depth += 1
            elif code[j] == "}":
                depth -= 1
                if depth == 0:
                    return j + 1
        return len(code)
    m = re.match(r"(?:if|while|for)\s*\(", code[i:])
    if m:
        end = _match_paren(code, i + m.end() - 1)
        return _statement_span(code, end)
    semi = code.find(";", i)
    return len(code) if semi == -1 else semi + 1


_SUCCESS_TEST = re.compile(
    r"==\s*(?:PSA_SUCCESS|0)\b|\b(?:PSA_SUCCESS|0)\s*==|^\s*!\s*\w+\s*$"
)


def _error_path(body: str, site: re.Match, full_code: str) -> str:
    """Text that runs when the call at ``site`` fails, as best read statically.

    The failure branch of the first if that tests the call (or its status
    variable); a branch that does not leave the function also runs the rest
    of the function. A success-gated if (``== PSA_SUCCESS``) makes the rest
    of the function the failure path. ``goto`` targets and the bodies of
    helper functions called there are included.
    """
    before = body[max(0, site.start() - 200): site.start()]
    stmt = re.split(r"[;{}]", before)[-1]
    cond = branch = None
    after_if = len(body)
    own_if = re.search(r"\bif\s*\($", stmt.rstrip()) or re.search(r"\bif\s*\(", stmt)
    if own_if:
        if_pos = site.start() - len(stmt) + own_if.start()
        lp = body.index("(", if_pos)
        cend = _match_paren(body, lp)
        cond = body[lp + 1: cend - 1]
        bend = _statement_span(body, cend)
        branch = body[cend:bend]
        after_if = bend
    else:
        m = re.search(r"\b(\w+)\s*=\s*(?:\([^()]*\)\s*)?$", stmt)
        call_end = _statement_span(body, site.start())
        if m:
            var = m.group(1)
            rest = body[call_end:]
            reassign = re.search(rf"\b{var}\s*=[^=]", rest)
            limit = reassign.start() if reassign else len(rest)
            for im in re.finditer(r"\bif\s*\(", rest[:limit]):
                lp = call_end + im.end() - 1
                cend = _match_paren(body, lp)
                c = body[lp + 1: cend - 1]
                if re.search(rf"\b{var}\b", c):
                    cond = c
                    bend = _statement_span(body, cend)
                    branch = body[cend:bend]
                    after_if = bend
                    break
        if cond is None:
            return body[call_end:]
    rest_of_fn = body[after_if:]
    if _SUCCESS_TEST.search(cond.replace(site.group(0), "")):
        path = rest_of_fn
    elif re.search(r"\b(?:return|goto)\b", branch):
        path = branch
    else:
        path = branch + rest_of_fn
    for label in re.findall(r"\bgoto\s+(\w+)\s*;", path):
        lm = re.search(rf"^\s*{label}\s*:(?!:)", body, re.MULTILINE)
        if lm:
            path += "\n" + body[lm.end():]
    for name, fbody in function_bodies(full_code):
        if re.search(rf"\b{name}\s*\(", path) and fbody:
            path += "\n" + fbody
    return path


def _error_paths_do(code: str, apis: list[str], cleanup: str) -> list[str]:
    """APIs (of ``apis``) whose failure path does not call ``cleanup``."""
    view = _code_view(code)
    missing = []
    for api in apis:
        found = False
        for _name, body in function_bodies(view):
            for site in re.finditer(rf"\b{api}\s*\(", body):
                found = True
                if not re.search(rf"\b{cleanup}\s*\(", _error_path(body, site, view)):
                    missing.append(api)
        if not found:
            missing.append(api)
    return sorted(set(missing))


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate HMAC-SHA256 behavioral flow properties."""
    details: list[CheckDetail] = []

    # Check 1: init before psa_mac_sign_setup, following calls into helpers (the
    # PSA work lives in the interface functions; init may be in main or in
    # each function)
    init_first = ordered_in_call_flow(
        generated_code, ["psa_crypto_init"], ['psa_mac_sign_setup']
    )
    details.append(
        CheckDetail(
            check_name="init_before_mac_setup",
            passed=init_first,
            expected="psa_crypto_init() before psa_mac_sign_setup()",
            actual="correct order" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: setup -> update -> finish ordering
    setup_pos = find_in_code(generated_code, "psa_mac_sign_setup")
    update_pos = find_in_code(generated_code, "psa_mac_update")
    finish_pos = find_in_code(generated_code, "psa_mac_sign_finish")
    correct_order = (
        setup_pos != -1
        and update_pos != -1
        and finish_pos != -1
        and setup_pos < update_pos < finish_pos
    )
    details.append(
        CheckDetail(
            check_name="mac_setup_update_finish_order",
            passed=correct_order,
            expected="psa_mac_sign_setup -> psa_mac_update -> psa_mac_sign_finish",
            actual="correct order" if correct_order else "wrong order or missing steps",
            check_type="constraint",
        )
    )

    # Check 3: MAC operation initialized (PSA_MAC_OPERATION_INIT)
    has_op_init = scoped_contains(generated_code, 'PSA_MAC_OPERATION_INIT', scope='code_only')
    details.append(
        CheckDetail(
            check_name="mac_operation_initialized",
            passed=has_op_init,
            expected="psa_mac_operation_t initialized with PSA_MAC_OPERATION_INIT",
            actual="present" if has_op_init else "missing (uninitialized operation risk)",
            check_type="constraint",
        )
    )

    # Check 4: PSA_KEY_TYPE_HMAC used for the key
    has_hmac_key_type = scoped_contains(generated_code, 'PSA_KEY_TYPE_HMAC', scope='code_only')
    details.append(
        CheckDetail(
            check_name="hmac_key_type",
            passed=has_hmac_key_type,
            expected="PSA_KEY_TYPE_HMAC used for HMAC key import",
            actual="present" if has_hmac_key_type else "missing (wrong key type)",
            check_type="constraint",
        )
    )

    # Check 5: Key destroyed after use
    has_destroy = scoped_contains(generated_code, 'psa_destroy_key', scope='code_only')
    details.append(
        CheckDetail(
            check_name="key_destroyed",
            passed=has_destroy,
            expected="psa_destroy_key() called to release key slot",
            actual="present" if has_destroy else "missing (key slot leak)",
            check_type="constraint",
        )
    )

    # Check 6: Result printed
    has_print = scoped_contains(generated_code, 'printk', scope='code_only') or scoped_contains(generated_code, 'printf', scope='code_only')
    details.append(
        CheckDetail(
            check_name="result_printed",
            passed=has_print,
            expected="MAC result or error printed",
            actual="present" if has_print else "missing",
            check_type="constraint",
        )
    )

    # Every PSA status is tested (prompt step 2 and 11): a failed init or a
    # failed MAC step must not be reported as a MAC.
    unchecked = [
        api
        for api in ("psa_crypto_init", "psa_mac_sign_setup", "psa_mac_update",
                    "psa_mac_sign_finish")
        if not _result_checked(generated_code, api)
    ]
    details.append(
        CheckDetail(
            check_name="psa_results_checked",
            passed=not unchecked,
            expected="psa_crypto_init/psa_mac_sign_setup/update/finish results tested",
            actual="all tested" if not unchecked else f"untested: {unchecked}",
            check_type="constraint",
        )
    )

    # Each MAC step's own failure path cleans up (step 14): the key is
    # destroyed after any failure once it exists, and the operation is aborted
    # once it has been set up. Judged per call (early return, goto label,
    # cleanup helper, or a success-gated chain with cleanup at the end); an
    # "any error block has it" test let one leaking path hide behind another.
    no_destroy = _error_paths_do(
        generated_code, ["psa_mac_sign_setup", "psa_mac_update", "psa_mac_sign_finish"],
        "psa_destroy_key",
    )
    details.append(
        CheckDetail(
            check_name="error_path_key_destroyed",
            passed=not no_destroy,
            expected="psa_destroy_key() on the failure path of setup, update and finish",
            actual="all paths" if not no_destroy else f"key leaked when failing: {no_destroy}",
            check_type="constraint",
        )
    )
    no_abort = _error_paths_do(
        generated_code, ["psa_mac_update", "psa_mac_sign_finish"], "psa_mac_abort"
    )
    details.append(
        CheckDetail(
            check_name="mac_abort_in_error_paths",
            passed=not no_abort,
            expected="psa_mac_abort() on the failure path of update and finish",
            actual="all paths" if not no_abort else f"not aborted when failing: {no_abort}",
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
