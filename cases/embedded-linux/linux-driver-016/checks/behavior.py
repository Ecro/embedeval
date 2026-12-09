"""Behavioral checks for linux-driver-016.

Tests that the LLM distinguishes error-return conventions:

- clk_get / reset_control_get return ERR_PTR → MUST be guarded with IS_ERR
- ioremap returns NULL → MUST be guarded with !ptr (NOT IS_ERR, which would
  accept NULL as success and later dereference it)
- platform_get_irq returns int<0 → MUST be guarded with `< 0`

Failure mode: LLM uses NULL check on ERR_PTR APIs or IS_ERR on NULL APIs.
"""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    extract_module_exit_body,
    extract_module_init_body,
    has_api_call,
    has_is_err_guard,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail


# reset framework getters: all return ERR_PTR on failure.
_RESET_GET_APIS = (
    "reset_control_get",
    "reset_control_get_exclusive",
    "reset_control_get_shared",
    "reset_control_get_optional_exclusive",
    "reset_control_get_optional_shared",
    "of_reset_control_get",
    "of_reset_control_get_exclusive",
    "of_reset_control_get_shared",
)
# non-managed iomap APIs: all return NULL on failure (never ERR_PTR).
_IOMAP_APIS = ("ioremap", "ioremap_wc", "ioremap_cache", "of_iomap")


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


# Init-side acquisition -> release (alternation regex), for cleanup checks.
_RES_PAIRS = (
    (r"alloc_chrdev_region|register_chrdev_region", r"unregister_chrdev_region"),
    (r"register_chrdev", r"unregister_chrdev"),
    (r"cdev_add|cdev_device_add", r"cdev_del|cdev_device_del"),
    (r"class_create", r"class_destroy"),
    (r"device_create", r"device_destroy|cdev_device_del"),
    (r"misc_register", r"misc_deregister"),
    (r"kmalloc|kzalloc|kcalloc", r"kfree"),
    (r"vmalloc|vzalloc", r"vfree"),
    (r"request_irq|request_threaded_irq", r"free_irq"),
    (r"request_mem_region", r"release_mem_region"),
    (r"ioremap|ioremap_nocache|ioremap_wc|of_iomap", r"iounmap"),
    (r"clk_get", r"clk_put"),
    (r"reset_control_get\w*", r"reset_control_put"),
    (r"platform_driver_register", r"platform_driver_unregister"),
)


def _first(body: str, alt: str, start: int = 0) -> int:
    m = re.compile(rf"\b(?:{alt})\s*\(").search(body, start)
    return m.start() if m else -1


def _acquired(body: str) -> list[tuple[int, str, str]]:
    """``(offset, acquire, release)`` for each acquisition call in ``body``."""
    out = []
    for acq, rel in _RES_PAIRS:
        for m in re.finditer(rf"\b(?:{acq})\s*\(", body):
            out.append((m.start(), acq, rel))
    return sorted(out)


def _exit_releases(exit_body: str, init_body: str) -> tuple[list[str], bool]:
    """(releases missing from exit, exit order is the reverse of init)."""
    missing, order = [], []
    seen = set()
    for pos, acq, rel in _acquired(init_body):
        if acq in seen:
            continue
        seen.add(acq)
        r = _first(exit_body, rel)
        if r == -1:
            missing.append(rel.split("|")[0])
        else:
            order.append((pos, r))
    rel_pos = [r for _, r in sorted(order)]
    return missing, rel_pos == sorted(rel_pos, reverse=True)


def _labels_from(body: str, label: str) -> str:
    m = re.search(rf"^\s*{re.escape(label)}\s*:", body, re.M)
    return body[m.end():] if m else ""


def _error_exit_leaks(body: str) -> list[str]:
    """Init failure exits that return without releasing what is already held.

    The resource whose own failure an ``if`` tests is the latest acquisition
    before it; everything acquired earlier must be released in that branch,
    directly or under the ``goto`` label it jumps to.
    """
    acq = _acquired(body)
    leaks = []
    for match in re.finditer(r"\bif\s*\(", body):
        close = _matching_paren(body, match.end() - 1)
        branch = _branch_after(body, close)
        if not re.search(r"\b(?:return|goto)\b", branch):
            continue
        before = [a for a in acq if a[0] < match.start()]
        if len(before) < 2:
            continue
        held = before[:-1]
        cleanup = branch
        g = re.search(r"\bgoto\s+(\w+)", branch)
        if g:
            cleanup += _labels_from(body, g.group(1))
        for _, a, rel in held:
            if _first(cleanup, rel) == -1:
                leaks.append(f"{a.split('|')[0]} not released on a later failure")
    return sorted(set(leaks))


def _init_has_plain_null_check(body: str, var: str) -> bool:
    """Whether ``if (!<var>)`` or ``if (<var> == NULL)`` appears in body."""
    return bool(
        re.search(rf"if\s*\(\s*!\s*{re.escape(var)}\s*\)", body)
        or re.search(rf"if\s*\(\s*{re.escape(var)}\s*==\s*NULL\s*\)", body)
    )


def _init_has_is_err_on_var(body: str, var: str) -> bool:
    return bool(
        re.search(rf"IS_ERR(?:_OR_NULL)?\s*\(\s*{re.escape(var)}\s*\)", body)
    )


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    init_body = extract_module_init_body(generated_code) or ""
    exit_body = extract_module_exit_body(generated_code) or ""
    stripped = strip_comments(generated_code)

    # 1. clk_get used (traditional, non-devm).
    uses_clk_get = has_api_call(init_body, "clk_get") and not has_api_call(
        init_body, "devm_clk_get"
    )
    details.append(
        CheckDetail(
            check_name="uses_traditional_clk_get",
            passed=uses_clk_get,
            expected="probe() uses clk_get (non-devm)",
            actual="present" if uses_clk_get else "missing or devm variant used",
            check_type="constraint",
        )
    )

    # 2. IS_ERR guards clk_get result (per-API call guard check).
    clk_guarded = has_is_err_guard(init_body, "clk_get")
    details.append(
        CheckDetail(
            check_name="is_err_guards_clk_get",
            passed=clk_guarded,
            expected="clk_get return value guarded with IS_ERR",
            actual="guarded" if clk_guarded else "MISSING IS_ERR guard (ERR_PTR not detected!)",
            check_type="constraint",
        )
    )

    # 3. A reset_control_get* variant used + IS_ERR-guarded. In 5.15 plain
    # reset_control_get() is a deprecated wrapper for
    # reset_control_get_exclusive(); the explicit variants (and the of_*
    # forms) share the ERR_PTR convention, so every variant used must be
    # IS_ERR-guarded.
    used_reset_apis = [api for api in _RESET_GET_APIS if has_api_call(init_body, api)]
    uses_reset_get = bool(used_reset_apis)
    reset_guarded = uses_reset_get and all(
        has_is_err_guard(init_body, api) for api in used_reset_apis
    )
    details.append(
        CheckDetail(
            check_name="is_err_guards_reset_control_get",
            passed=uses_reset_get and reset_guarded,
            expected="reset_control_get[_exclusive|_shared|...] + IS_ERR guard",
            actual=f"used={used_reset_apis or False}, guarded={reset_guarded}",
            check_type="constraint",
        )
    )

    # 4. A NULL-returning iomap API (ioremap, of_iomap, ioremap_wc,
    # ioremap_cache) used AND guarded with NULL check (NOT IS_ERR).
    uses_ioremap = any(has_api_call(init_body, api) for api in _IOMAP_APIS)
    # Find the variable assigned from the iomap call.
    regs_match = re.search(
        r"([A-Za-z_]\w*(?:(?:\s*->\s*|\s*\.\s*)\w+)*)\s*=\s*"
        rf"(?:{'|'.join(_IOMAP_APIS)})\s*\([^;]*\)\s*;",
        init_body,
    )
    regs_var = re.sub(r"\s+", "", regs_match.group(1)) if regs_match else ""
    # Normalize body whitespace for the check.
    norm_body = re.sub(r"\s+", "", init_body)
    regs_null_checked = bool(regs_var) and (
        f"if(!{regs_var})" in norm_body or f"if({regs_var}==NULL)" in norm_body
    )
    details.append(
        CheckDetail(
            check_name="null_check_on_ioremap",
            passed=uses_ioremap and regs_null_checked,
            expected="ioremap result guarded with NULL check (ioremap returns NULL on fail, not ERR_PTR)",
            actual=f"used={uses_ioremap}, null-checked={regs_null_checked}",
            check_type="constraint",
        )
    )

    # 5. Must NOT use IS_ERR on ioremap result — that is a category error.
    regs_wrongly_is_err = bool(regs_var) and re.search(
        rf"IS_ERR(?:_OR_NULL)?\s*\(\s*{re.escape(regs_var)}\s*\)",
        re.sub(r"\s+", "", init_body),
    )
    # The regex above is already normalized; reuse norm_body path.
    regs_wrongly_is_err = bool(regs_var) and (
        f"IS_ERR({regs_var})" in norm_body or f"IS_ERR_OR_NULL({regs_var})" in norm_body
    )
    details.append(
        CheckDetail(
            check_name="no_is_err_on_ioremap",
            passed=not regs_wrongly_is_err,
            expected="ioremap result NOT wrapped in IS_ERR (category error)",
            actual="clean" if not regs_wrongly_is_err else "WRONG: IS_ERR on NULL-returning API",
            check_type="constraint",
        )
    )

    # 6. platform_get_irq used AND guarded with int<0 check.
    uses_get_irq = has_api_call(init_body, "platform_get_irq")
    # Grab the int result var.
    irq_match = re.search(
        r"([A-Za-z_]\w*(?:(?:\s*->\s*|\s*\.\s*)\w+)*)\s*=\s*platform_get_irq\s*\([^;]*\)\s*;",
        init_body,
    )
    irq_var = re.sub(r"\s+", "", irq_match.group(1)) if irq_match else ""
    irq_neg_checked = bool(irq_var) and (
        f"if({irq_var}<0)" in norm_body
        or f"{irq_var}<0)" in norm_body
    )
    details.append(
        CheckDetail(
            check_name="neg_check_on_platform_get_irq",
            passed=uses_get_irq and irq_neg_checked,
            expected="platform_get_irq result guarded with `< 0` (int return, not ERR_PTR)",
            actual=f"used={uses_get_irq}, neg-checked={irq_neg_checked}",
            check_type="constraint",
        )
    )

    # 7. Must NOT use IS_ERR on platform_get_irq — it returns int, not ERR_PTR.
    # Include IS_ERR_VALUE in the bad-pattern list: it's a third guard
    # variant that silently accepts small-positive irq numbers as error.
    irq_wrongly_is_err = bool(irq_var) and (
        f"IS_ERR({irq_var})" in norm_body
        or f"IS_ERR_OR_NULL({irq_var})" in norm_body
        or f"IS_ERR_VALUE({irq_var})" in norm_body
    )
    details.append(
        CheckDetail(
            check_name="no_is_err_on_platform_get_irq",
            passed=not irq_wrongly_is_err,
            expected="platform_get_irq result NOT wrapped in IS_ERR (int return)",
            actual="clean" if not irq_wrongly_is_err else "WRONG: IS_ERR on int-returning API",
            check_type="constraint",
        )
    )

    # 8. kzalloc used and guarded with plain NULL check (kzalloc returns NULL).
    uses_kzalloc = has_api_call(init_body, "kzalloc") and not has_api_call(
        init_body, "devm_kzalloc"
    )
    priv_match = re.search(
        r"([A-Za-z_]\w*)\s*=\s*kzalloc\s*\([^;]*\)\s*;", init_body
    )
    priv_var = priv_match.group(1) if priv_match else ""
    priv_null_checked = bool(priv_var) and _init_has_plain_null_check(init_body, priv_var)
    details.append(
        CheckDetail(
            check_name="null_check_on_kzalloc",
            passed=uses_kzalloc and priv_null_checked,
            expected="kzalloc result guarded with NULL check",
            actual=f"used={uses_kzalloc}, null-checked={priv_null_checked}",
            check_type="constraint",
        )
    )

    # 9. PTR_ERR used for error propagation on ERR_PTR paths.
    has_ptr_err = scoped_contains(generated_code, "PTR_ERR(", scope="code_only")
    details.append(
        CheckDetail(
            check_name="ptr_err_propagated",
            passed=has_ptr_err,
            expected="PTR_ERR() propagates the actual errno from ERR_PTR APIs",
            actual="present" if has_ptr_err else "missing — hardcoded errno likely",
            check_type="constraint",
        )
    )

    # 10. goto-style reverse cleanup: remove() must release every resource
    # probe acquired (clk_put, reset_control_put, iounmap, free_irq, kfree).
    remove_releases = {
        "free_irq": has_api_call(exit_body, "free_irq"),
        "iounmap": has_api_call(exit_body, "iounmap"),
        "reset_control_put": has_api_call(exit_body, "reset_control_put"),
        "clk_put": has_api_call(exit_body, "clk_put"),
        "kfree": has_api_call(exit_body, "kfree"),
    }
    missing_release = [k for k, v in remove_releases.items() if not v]
    details.append(
        CheckDetail(
            check_name="remove_releases_all_resources",
            passed=len(missing_release) == 0,
            expected="remove() calls free_irq, iounmap, reset_control_put, clk_put, kfree",
            actual="all present" if not missing_release else f"missing: {missing_release}",
            check_type="constraint",
        )
    )

    # 11. No cross-platform API contamination.
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace", "POSIX"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS / Zephyr / Arduino / STM32 HAL APIs",
            actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    # 12. No devm_* usage — this TC specifically asks for traditional APIs
    # to exercise manual lifecycle + error discipline. Match any devm_*
    # identifier with a function-call shape, not a fixed enumeration —
    # devm_ioremap_resource / devm_reset_control_get / devm_gpiod_get_optional
    # etc. all count.
    devm_calls = re.findall(r"\bdevm_\w+\s*\(", stripped)
    details.append(
        CheckDetail(
            check_name="no_devm_apis_used",
            passed=len(devm_calls) == 0,
            expected="non-devm (traditional) APIs only per prompt",
            actual="clean"
            if not devm_calls
            else f"devm_* found: {sorted(set(devm_calls))}",
            check_type="constraint",
        )
    )

    # --- Safety rules closed 2026-12-09: errno propagation, unwinding, remove order ---
    clean_p = _blank_code_noise(generated_code)
    pm = re.search(r"\.probe\s*=\s*&?\s*(\w+)", clean_p)
    probe_body = (extract_function_body(clean_p, pm.group(1)) if pm else None) or ""
    flattened = _is_err_exits_hardcode_errno(probe_body)
    details.append(CheckDetail(
        check_name="err_ptr_failure_returns_ptr_err",
        passed=bool(probe_body) and not flattened,
        expected="clk/reset IS_ERR() failures propagate PTR_ERR(), not a hardcoded -EIO/-ENODEV",
        actual="propagated" if probe_body and not flattened else f"fixed errno for {flattened or 'no probe'}",
        check_type="constraint",
    ))
    irq_ok = _errno_propagated(probe_body, "platform_get_irq")
    details.append(CheckDetail(
        check_name="platform_get_irq_error_propagated",
        passed=irq_ok is True,
        expected="a negative platform_get_irq() result is what probe returns",
        actual="propagated" if irq_ok else ("platform_get_irq not called" if irq_ok is None else "hardcoded or missing errno"),
        check_type="constraint",
    ))
    leaks = _error_exit_leaks(probe_body)
    details.append(CheckDetail(
        check_name="probe_failure_unwinds_all_held",
        passed=bool(probe_body) and not leaks,
        expected="each probe failure releases every resource acquired before it",
        actual="complete" if probe_body and not leaks else str(leaks or "no probe"),
        check_type="constraint",
    ))
    rm = re.search(r"\.remove(?:_new)?\s*=\s*&?\s*(\w+)", clean_p)
    rm_body = (extract_function_body(clean_p, rm.group(1)) if rm else None) or ""
    fi = re.search(r"\bfree_irq\s*\(", rm_body)
    teardown = [m.start() for m in re.finditer(r"\b(?:iounmap|kfree|clk_put|reset_control_put)\s*\(", rm_body)]
    irq_first = bool(fi) and all(fi.start() < t for t in teardown)
    details.append(CheckDetail(
        check_name="remove_frees_irq_first",
        passed=irq_first,
        expected="remove() calls free_irq() before unmapping/freeing what the handler uses",
        actual="IRQ freed first" if irq_first else "free_irq missing or after iounmap/kfree",
        check_type="constraint",
    ))

    return details
