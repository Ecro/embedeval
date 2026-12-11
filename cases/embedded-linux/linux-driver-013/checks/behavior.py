"""Behavioral checks for linux-driver-013.

Validates that the driver uses devm_* managed resources end-to-end, never
pairs a devm_* acquisition with a manual free (CVE-2026-23068 pattern), and
guards every ERR_PTR-returning API with IS_ERR.
"""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    extract_module_exit_body,
    extract_module_init_body,
    has_any_api_call,
    has_api_call,
    has_is_err_guard,
    has_manual_free_paired_with_devm,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail


def _matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _branch_after(text: str, close_paren: int) -> str:
    """Statement (or brace block) that follows an ``if (...)`` condition."""
    i = close_paren + 1
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        depth = 0
        for j in range(i, len(text)):
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                return text[i : j + 1]
        return text[i:]
    end = text.find(";", i)
    return text[i : (end + 1 if end != -1 else len(text))]


def _error_exit(branch: str, var: str | None) -> bool:
    """The branch leaves with an error: goto, or return of -E*/PTR_ERR/the result."""
    if re.search(r"\bgoto\s+\w+", branch):
        return True
    for m in re.finditer(r"\breturn\b([^;]*);", branch):
        expr = m.group(1).strip()
        if re.search(r"-\s*E[A-Z]{2,}\b|\bPTR_ERR\s*\(|\bdev_err_probe\s*\(", expr):
            return True
        if var and re.fullmatch(rf"\(?\s*{re.escape(var)}\s*\)?", expr):
            return True
    return False


def _result_propagated(body: str, api: str) -> bool | None:
    """Every call of ``api`` in ``body`` has its failure turned into an error exit.

    Accepts ``if (api(...)) return -E..;``, ``return api(...);``,
    ``x = api(...); if (x ...) { ... return x / -E.. / goto ..; }`` and the
    ``if (x == 0) {...} return x;`` shape. None when ``api`` is not called.
    """
    sites = [m for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body)]
    if not sites:
        return None
    for m in sites:
        call_end = _matching_paren(body, m.end() - 1)
        stmt_start = max(body.rfind(";", 0, m.start()), body.rfind("{", 0, m.start()), body.rfind("}", 0, m.start()))
        prefix = body[stmt_start + 1 : m.start()]
        if re.search(r"\breturn\b", prefix):
            continue
        cond = re.search(r"\b(?:if|while)\s*\(", prefix)
        if cond:
            close = _matching_paren(body, stmt_start + 1 + cond.end() - 1)
            if _error_exit(_branch_after(body, close), None):
                continue
            return False
        lhs = re.search(r"([A-Za-z_][\w\.\->\[\]]*)\s*=\s*(?:\(\s*\w+\s*\*?\s*\)\s*)?$", prefix)
        if not lhs:
            return False
        var = re.sub(r"\s+", "", lhs.group(1))
        rest = body[call_end + 1 :]
        ok = False
        for c in re.finditer(r"\bif\s*\(", rest):
            close = _matching_paren(rest, c.end() - 1)
            if re.search(rf"(?<![\w>.]){re.escape(var)}\b", re.sub(r"\s+", "", rest[c.end() : close])):
                if _error_exit(_branch_after(rest, close), var):
                    ok = True
                    break
        if not ok and re.search(rf"\breturn\s*\(?\s*{re.escape(var)}\s*\)?\s*;", rest):
            ok = True
        if not ok:
            return False
    return True


def _label_tail(body: str, branch: str) -> str:
    """Branch text plus, for ``goto label``, the code under that label."""
    g = re.search(r"\bgoto\s+(\w+)", branch)
    if not g:
        return branch
    lm = re.search(rf"^\s*{re.escape(g.group(1))}\s*:", body, re.M)
    return branch + (body[lm.end():] if lm else "")


def _is_err_exits_hardcode_errno(body: str) -> list[str]:
    """IS_ERR(x) failure exits that return a fixed errno instead of PTR_ERR(x)."""
    bad = []
    for m in re.finditer(r"\bif\s*\(", body):
        close = _matching_paren(body, m.end() - 1)
        cond = body[m.end() : close]
        isr = re.search(r"(?<!!)\bIS_ERR(?:_OR_NULL)?\s*\(\s*([^()]+?)\s*\)", cond)
        if not isr or re.search(r"!\s*IS_ERR", cond):
            continue
        branch = _branch_after(body, close)
        if not re.search(r"\b(?:return|goto)\b", branch):
            continue
        if re.search(r"\bPTR_ERR(?:_OR_ZERO)?\s*\(|\bdev_err_probe\s*\(", branch):
            continue
        bad.append(re.sub(r"\s+", "", isr.group(1)))
    return bad


def _errno_propagated(body: str, api: str) -> bool | None:
    """``x = api(...)``; a negative ``x`` is returned as-is (not a fixed errno)."""
    found = None
    for m in re.finditer(rf"([A-Za-z_][\w\.\->]*)\s*=\s*{re.escape(api)}\s*\(", body):
        var = re.sub(r"\s+", "", m.group(1))
        ve = re.escape(var)
        rest = body[_matching_paren(body, m.end() - 1) + 1 :]
        ok = False
        for c in re.finditer(r"\bif\s*\(", rest):
            close = _matching_paren(rest, c.end() - 1)
            cond = re.sub(r"\s+", "", rest[c.end() : close])
            if not re.search(rf"(?<![\w>.]){ve}(?:<0|<=0)|0>{ve}\b|\bIS_ERR_VALUE\({ve}\)", cond):
                continue
            branch = _label_tail(rest, _branch_after(rest, close))
            norm = re.sub(r"\s+", "", branch)
            if re.search(rf"\breturn\(?{ve}\)?;", norm) or re.search(rf"dev_err_probe\([^;]*,{ve}[,)]", norm) or (
                re.search(rf"=\(?{ve}\)?;", norm) and "goto" in norm
            ):
                ok = True
            break
        found = ok if found is None else (found and ok)
    return found


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    init_body = extract_module_init_body(generated_code) or ""
    exit_body = extract_module_exit_body(generated_code) or ""

    # 1. devm_kzalloc used for per-device state
    uses_devm_kzalloc = has_api_call(init_body, "devm_kzalloc")
    details.append(
        CheckDetail(
            check_name="devm_kzalloc_used_in_probe",
            passed=uses_devm_kzalloc,
            expected="probe() allocates per-device state with devm_kzalloc",
            actual="present" if uses_devm_kzalloc else "missing",
            check_type="constraint",
        )
    )

    # 2. Register bank mapped via devm_platform_ioremap_resource
    # Any managed mapping counts: the _byname and get_and_ variants and
    # devm_ioremap_resource/devm_ioremap are released by devres like
    # devm_platform_ioremap_resource.
    uses_devm_ioremap = has_any_api_call(
        init_body,
        [
            "devm_platform_ioremap_resource",
            "devm_platform_ioremap_resource_byname",
            "devm_platform_get_and_ioremap_resource",
            "devm_ioremap_resource",
            "devm_ioremap",
        ],
    )
    details.append(
        CheckDetail(
            check_name="devm_ioremap_used",
            passed=uses_devm_ioremap,
            expected="probe() maps registers via devm_platform_ioremap_resource",
            actual="present" if uses_devm_ioremap else "missing",
            check_type="constraint",
        )
    )

    # 3. Optional clock acquired via devm_clk_get_optional (or devm_clk_get)
    uses_devm_clk = has_api_call(init_body, "devm_clk_get_optional") or has_api_call(
        init_body, "devm_clk_get"
    )
    details.append(
        CheckDetail(
            check_name="devm_clk_get_used",
            passed=uses_devm_clk,
            expected="probe() acquires clock via devm_clk_get_optional",
            actual="present" if uses_devm_clk else "missing",
            check_type="constraint",
        )
    )

    # 4. GPIO descriptor acquired via devm_gpiod_get (or _optional variant).
    # Per CLAUDE.md rule on API variants: accept both spellings. Note that
    # for a *reset* GPIO the mandatory form is preferred — _optional would
    # allow the pin to be absent, which is semantically weak for reset —
    # but we do not enforce that distinction at the check level.
    uses_devm_gpiod = has_api_call(init_body, "devm_gpiod_get") or has_api_call(
        init_body, "devm_gpiod_get_optional"
    )
    details.append(
        CheckDetail(
            check_name="devm_gpiod_get_used",
            passed=uses_devm_gpiod,
            expected="probe() acquires GPIO via devm_gpiod_get / devm_gpiod_get_optional",
            actual="present" if uses_devm_gpiod else "missing",
            check_type="constraint",
        )
    )

    # 5. Threaded IRQ registered via devm_request_threaded_irq
    uses_devm_irq = has_api_call(init_body, "devm_request_threaded_irq")
    details.append(
        CheckDetail(
            check_name="devm_threaded_irq_used",
            passed=uses_devm_irq,
            expected="probe() registers IRQ with devm_request_threaded_irq",
            actual="present" if uses_devm_irq else "missing",
            check_type="constraint",
        )
    )

    # 6. IS_ERR guards every ERR_PTR-returning API used in probe
    # (devm_clk_get_optional, devm_gpiod_get, devm_ioremap_resource,
    #  devm_platform_ioremap_resource)
    err_ptr_apis = [
        "devm_clk_get_optional",
        "devm_clk_get",
        "devm_gpiod_get",
        "devm_gpiod_get_optional",
        "devm_platform_ioremap_resource",
        "devm_ioremap_resource",
    ]
    missing_guards: list[str] = []
    for api in err_ptr_apis:
        if has_api_call(init_body, api) and not has_is_err_guard(init_body, api):
            missing_guards.append(api)
    details.append(
        CheckDetail(
            check_name="is_err_guards_err_ptr_apis",
            passed=len(missing_guards) == 0,
            expected="IS_ERR guards every ERR_PTR-returning API result",
            actual="all guarded"
            if not missing_guards
            else f"unguarded: {missing_guards}",
            check_type="constraint",
        )
    )

    # 7. No manual free paired with any devm_* (CVE-2026-23068 pattern).
    # Checked across the whole source, not just probe/remove, because the
    # bug surfaces wherever the manual free lives.
    double_free_pairs = has_manual_free_paired_with_devm(generated_code)
    details.append(
        CheckDetail(
            check_name="no_manual_free_for_devm_resource",
            passed=len(double_free_pairs) == 0,
            expected="No manual free paired with a devm_* managed resource",
            actual="clean"
            if not double_free_pairs
            else f"double-free risk: {double_free_pairs}",
            check_type="constraint",
        )
    )

    # 8. remove() body is effectively empty-of-cleanup. Allow dev_info /
    # platform_set_drvdata(NULL) / return statements; reject actual
    # release calls the devm layer already performs.
    forbidden_in_remove = [
        "free_irq",
        "iounmap",
        "clk_put",
        "gpiod_put",
        "kfree",
        "devm_kfree",  # redundant — devm frees on detach
    ]
    remove_violations = [
        api for api in forbidden_in_remove if has_api_call(exit_body, api)
    ]
    details.append(
        CheckDetail(
            check_name="remove_does_not_double_free",
            passed=len(remove_violations) == 0,
            expected="remove() does not manually release devm-managed resources",
            actual="clean"
            if not remove_violations
            else f"forbidden release calls in remove: {remove_violations}",
            check_type="constraint",
        )
    )

    # 9. Probe returns PTR_ERR on error-pointer failure paths
    # (error propagation, not -EIO or hardcoded errno).
    has_ptr_err = scoped_contains(generated_code, "PTR_ERR(", scope="code_only")
    details.append(
        CheckDetail(
            check_name="ptr_err_used_for_error_propagation",
            passed=has_ptr_err,
            expected="PTR_ERR() propagates the actual error code from ERR_PTR APIs",
            actual="present" if has_ptr_err else "missing",
            check_type="constraint",
        )
    )

    # 10. No plain kzalloc/kmalloc for the per-device state (would be
    # correct C but leaks on probe failure path without goto cleanup).
    # scoped_contains(..., scope='code_only') per CLAUDE.md 2026-04-19:
    # strip both comments AND string literals so pr_err("use kzalloc")
    # doesn't false-positive this check.
    has_plain_kzalloc_for_state = scoped_contains(
        generated_code, "kzalloc(", scope="code_only"
    ) and not scoped_contains(generated_code, "devm_kzalloc", scope="code_only")
    details.append(
        CheckDetail(
            check_name="no_plain_kzalloc_for_device_state",
            passed=not has_plain_kzalloc_for_state,
            expected="per-device state uses devm_kzalloc, not plain kzalloc",
            actual="clean"
            if not has_plain_kzalloc_for_state
            else "plain kzalloc found (would leak on probe failure)",
            check_type="constraint",
        )
    )

    # 11. No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace", "POSIX"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS / Zephyr / Arduino / STM32 HAL APIs",
            actual="clean"
            if not cross_plat
            else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    # --- Safety rules closed 2026-12-09: errno propagation in probe ---
    clean_p = _blank_code_noise(generated_code)
    pm = re.search(r"\.probe\s*=\s*&?\s*(\w+)", clean_p)
    probe_body = (extract_function_body(clean_p, pm.group(1)) if pm else None) or ""
    flattened = _is_err_exits_hardcode_errno(probe_body)
    details.append(CheckDetail(
        check_name="err_ptr_failure_returns_ptr_err",
        passed=bool(probe_body) and not flattened,
        expected="IS_ERR() failure exits return PTR_ERR() (keeps -EPROBE_DEFER), not a fixed errno",
        actual="propagated" if probe_body and not flattened else f"fixed errno for {flattened or 'no probe'}",
        check_type="constraint",
    ))
    irq_ok = _errno_propagated(probe_body, "platform_get_irq")
    details.append(CheckDetail(
        check_name="platform_get_irq_error_propagated",
        passed=irq_ok is True,
        expected="a negative platform_get_irq() result is returned from probe",
        actual="propagated" if irq_ok else ("platform_get_irq not called" if irq_ok is None else "negative IRQ not checked/returned"),
        check_type="constraint",
    ))

    return details
