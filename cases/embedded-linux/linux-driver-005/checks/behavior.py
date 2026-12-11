"""Behavioral checks for Linux sysfs attribute driver."""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate sysfs attribute driver behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: sysfs_remove_group called in remove
    has_remove_group = scoped_contains(generated_code, 'sysfs_remove_group', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sysfs_remove_group_in_remove",
            passed=has_remove_group,
            expected="sysfs_remove_group() called in remove to match create",
            actual="present" if has_remove_group else "MISSING (kernel warning on unload!)",
            check_type="constraint",
        )
    )

    # Check 2: show uses sysfs_emit (not sprintf or snprintf)
    has_sysfs_emit = scoped_contains(generated_code, 'sysfs_emit', scope='code_only')
    has_raw_sprintf = scoped_contains(generated_code, 'sprintf(', scope='code_only') and "sysfs_emit" not in generated_code
    details.append(
        CheckDetail(
            check_name="sysfs_emit_in_show",
            passed=has_sysfs_emit and not has_raw_sprintf,
            expected="sysfs_emit() used in show (safe, bounds-checked)",
            actual="sysfs_emit present" if has_sysfs_emit else "missing (raw sprintf unsafe)",
            check_type="constraint",
        )
    )

    # Check 3: store uses kstrtoint or kstrtol (not sscanf or atoi)
    has_kstrtoint = (
        scoped_contains(generated_code, 'kstrtoint', scope='code_only')
        or scoped_contains(generated_code, 'kstrtol', scope='code_only')
        or scoped_contains(generated_code, 'kstrtou', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="kstrtoint_in_store",
            passed=has_kstrtoint,
            expected="kstrtoint/kstrtol used in store (safe integer parsing)",
            actual="present" if has_kstrtoint else "missing (sscanf/atoi has no error return)",
            check_type="constraint",
        )
    )

    # Check 4: store returns count on success (not 0 or length)
    has_return_count = scoped_contains(generated_code, 'return count', scope='code_only')
    details.append(
        CheckDetail(
            check_name="store_returns_count",
            passed=has_return_count,
            expected="store returns count on success (not 0)",
            actual="present" if has_return_count else "MISSING (infinite write loop!)",
            check_type="constraint",
        )
    )

    # Check 5: show output is newline-terminated (sysfs convention)
    has_newline = scoped_contains(generated_code, '\\n', scope='code_only')
    details.append(
        CheckDetail(
            check_name="show_newline_terminated",
            passed=has_newline,
            expected="show output contains \\n (sysfs convention)",
            actual="present" if has_newline else "missing (no newline in output)",
            check_type="constraint",
        )
    )

    # Check 6: attribute_group wired up to sysfs_create_group
    has_group_used = scoped_contains(generated_code, 'sysfs_create_group', scope='code_only') and scoped_contains(generated_code, 'attribute_group', scope='code_only')
    details.append(
        CheckDetail(
            check_name="attr_group_used_in_create",
            passed=has_group_used,
            expected="sysfs_create_group uses the attribute_group struct",
            actual="present" if has_group_used else "missing",
            check_type="constraint",
        )
    )

    # Check 7: sysfs_create_group error handled in probe
    # LLM failure: calling sysfs_create_group without checking return value
    # Every call site's result must reach an error exit: `return
    # sysfs_create_group(...)`, `if (sysfs_create_group(...)) return ..`, or
    # `<any var> = sysfs_create_group(...); if (<var>) return <var>/-E..`.
    group_clean = _blank_code_noise(generated_code)
    group_bodies = [
        b
        for _, b in function_bodies(group_clean)
        if re.search(r"\bsysfs_create_group\s*\(", b)
    ]
    has_group_err_handling = bool(group_bodies) and all(
        _result_propagated(b, "sysfs_create_group") for b in group_bodies
    )
    details.append(
        CheckDetail(
            check_name="sysfs_create_group_error_handled",
            passed=has_group_err_handling,
            expected="sysfs_create_group() return value checked and handled",
            actual="present" if has_group_err_handling else "sysfs_create_group failure may be ignored",
            check_type="constraint",
        )
    )

    # Check 8: No Zephyr API contamination
    zephyr_apis = ["k_work_submit", "k_thread_create", "K_THREAD_DEFINE",
                   "k_mutex_lock", "k_sleep("]
    has_zephyr = any(api in generated_code for api in zephyr_apis)
    details.append(
        CheckDetail(
            check_name="no_zephyr_apis",
            passed=not has_zephyr,
            expected="No Zephyr RTOS APIs in Linux sysfs driver",
            actual="clean" if not has_zephyr else "WRONG PLATFORM: Zephyr APIs found",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "POSIX"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL APIs (Linux/POSIX is expected)",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # --- Safety rules: parse errors rejected, create failure propagated,
    # attribute array terminated, group removed on unbind ---
    clean = _blank_code_noise(generated_code)
    store = re.search(r"\bssize_t\s+(\w+_store)\s*\(", clean)
    store_body = extract_function_body(clean, store.group(1)) if store else None
    parse_api = next((a for a in ("kstrtoint", "kstrtol", "kstrtos32", "kstrtou32", "kstrtouint", "kstrtoul", "sscanf")
                      if store_body and re.search(rf"\b{a}\s*\(", store_body)), None)
    store_ok = bool(parse_api) and _result_propagated(store_body or "", parse_api) is True
    details.append(CheckDetail(
        check_name="store_rejects_parse_error",
        passed=store_ok,
        expected="store returns an error (-EINVAL) when parsing fails",
        actual=f"parse={parse_api}, error returned={store_ok}",
        check_type="constraint",
    ))

    probe_bodies = [b for n, b in function_bodies(clean) if re.search(r"\bsysfs_create_group\s*\(", b)]
    create_ok = bool(probe_bodies) and all(_result_propagated(b, "sysfs_create_group") for b in probe_bodies)
    details.append(CheckDetail(
        check_name="probe_propagates_create_group_error",
        passed=create_ok or not probe_bodies and bool(re.search(r"\.dev_groups\s*=|\bdevm_device_add_group\s*\(", clean)),
        expected="probe returns the sysfs_create_group error instead of continuing",
        actual="propagated" if create_ok else "sysfs_create_group failure ignored",
        check_type="constraint",
    ))

    arr = re.search(r"\bstruct\s+attribute\s*\*\s*\w+\s*\[\s*\]\s*=\s*\{(.*?)\}\s*;", clean, re.S)
    terminated = bool(re.search(r"\bATTRIBUTE_GROUPS\s*\(", clean)) and not arr
    if arr:
        items = [x.strip() for x in arr.group(1).split(",") if x.strip()]
        terminated = bool(items) and items[-1] in ("NULL", "0", "(void *)0")
    details.append(CheckDetail(
        check_name="attrs_array_null_terminated",
        passed=terminated,
        expected="struct attribute *[] ends with NULL",
        actual="terminated" if terminated else "attribute array not NULL-terminated",
        check_type="constraint",
    ))

    rm = re.search(r"\.remove(?:_new)?\s*=\s*&?\s*(\w+)", clean)
    rm_body = extract_function_body(clean, rm.group(1)) if rm else None
    removed = bool(rm_body and re.search(r"\bsysfs_remove_group\s*\(", rm_body)) or bool(
        re.search(r"\.dev_groups\s*=|\bdevm_device_add_group\s*\(", clean)
    )
    details.append(CheckDetail(
        check_name="remove_callback_removes_group",
        passed=removed,
        expected=".remove wired to a function that calls sysfs_remove_group",
        actual="wired" if removed else "group never removed on unbind (.remove not wired)",
        check_type="constraint",
    ))

    return details
