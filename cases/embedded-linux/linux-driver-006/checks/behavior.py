"""Behavioral checks for Linux ioctl driver with input validation."""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    extract_module_exit_body,
    extract_module_init_body,
    function_bodies,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail

# Calls in module init that leave state behind once they succeed.
_ACQUIRE_APIS = (
    "alloc_chrdev_region",
    "register_chrdev_region",
    "register_chrdev",
    "cdev_add",
    "class_create",
    "device_create",
    "misc_register",
    "kmalloc",
    "kzalloc",
    "vmalloc",
    "request_irq",
    "request_mem_region",
)
_RELEASE_APIS = (
    "unregister_chrdev_region",
    "unregister_chrdev",
    "cdev_del",
    "class_destroy",
    "device_destroy",
    "misc_deregister",
    "kfree",
    "vfree",
    "free_irq",
    "release_mem_region",
)
_ACQUIRE_RE = re.compile(rf"\b(?:{'|'.join(_ACQUIRE_APIS)})\s*\(")
_RELEASE_RE = re.compile(rf"\b(?:{'|'.join(_RELEASE_APIS)})\s*\(")


def _module_fn_body(code: str, macro: str) -> str | None:
    """Body of the function registered with module_init()/module_exit()."""
    clean = strip_comments(code)
    m = re.search(rf"\b{macro}\s*\(\s*(\w+)\s*\)", clean)
    body = extract_function_body(clean, m.group(1)) if m else None
    if body is None:
        body = (extract_module_init_body if macro == "module_init" else extract_module_exit_body)(code)
    return body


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
    (r"ioremap|ioremap_nocache", r"iounmap"),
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


def _user_ptr_names(clean: str) -> set[str]:
    names = set(re.findall(r"\blong\s+\w+\s*\([^)]*\bunsigned\s+long\s+(\w+)\s*\)", clean))
    names |= set(re.findall(r"__user\s*\*\s*(\w+)", clean))
    return names


def _first_args(body: str, api: str) -> list[list[str]]:
    out = []
    for m in re.finditer(rf"\b{api}\s*\(", body):
        close = _matching_paren(body, m.end() - 1)
        args, depth, cur = [], 0, ""
        for ch in body[m.end() : close]:
            depth += {"(": 1, ")": -1}.get(ch, 0)
            if ch == "," and depth == 0:
                args.append(cur.strip())
                cur = ""
            else:
                cur += ch
        args.append(cur.strip())
        out.append(args)
    return out


def _error_exits(body: str) -> list[tuple[int, str]]:
    """``(offset, branch)`` of every ``if (...)`` branch that returns or jumps.

    Handles both ``if (c) { ...; return x; }`` and brace-less
    ``if (c)\\n\\treturn x;``.
    """
    exits: list[tuple[int, str]] = []
    for match in re.finditer(r"\bif\s*\(", body):
        pos, depth = match.end(), 1
        while pos < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[pos], 0)
            pos += 1
        while pos < len(body) and body[pos].isspace():
            pos += 1
        if pos < len(body) and body[pos] == "{":
            depth, end = 0, pos
            for end in range(pos, len(body)):
                depth += {"{": 1, "}": -1}.get(body[end], 0)
                if depth == 0:
                    break
            branch = body[pos : end + 1]
        else:
            end = body.find(";", pos)
            branch = body[pos : len(body) if end == -1 else end + 1]
        if re.search(r"\b(?:return|goto)\b", branch):
            exits.append((match.start(), branch))
    return exits


def _init_error_paths_release(code: str) -> bool:
    """Every init failure exit after the 2nd acquisition releases something.

    The failure check for the *first* acquisition has nothing to undo, so a
    single-step init (``misc_register`` and return its error) is correct. Once
    one resource is held, a later failure exit must release (directly, or by
    ``goto`` to a label that does).
    """
    body = extract_module_init_body(code)
    if body is None:
        return False
    acquisitions = [m.start() for m in _ACQUIRE_RE.finditer(body)]
    if not acquisitions:
        return False
    labels_release = any(
        _RELEASE_RE.search(body[m.end() :])
        for m in re.finditer(r"^\s*\w+:\s*$", body, re.MULTILINE)
    )
    for pos, branch in _error_exits(body):
        held = sum(1 for a in acquisitions if a < pos)
        if held < 2:
            continue
        if _RELEASE_RE.search(branch):
            continue
        if re.search(r"\bgoto\b", branch) and labels_release:
            continue
        return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate ioctl driver security and behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: _IOC_TYPE validated (critical security check)
    has_ioc_type = scoped_contains(generated_code, '_IOC_TYPE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="ioc_type_validated",
            passed=has_ioc_type,
            expected="_IOC_TYPE(cmd) validated against magic number",
            actual="present" if has_ioc_type else "MISSING (accepts commands for other drivers!)",
            check_type="constraint",
        )
    )

    # Check 2: _IOC_NR range check or equivalent bounds check
    has_ioc_nr = scoped_contains(generated_code, '_IOC_NR', scope='code_only')
    details.append(
        CheckDetail(
            check_name="ioc_nr_range_checked",
            passed=has_ioc_nr,
            expected="_IOC_NR(cmd) checked against supported range",
            actual="present" if has_ioc_nr else "missing (unbounded command range)",
            check_type="constraint",
        )
    )

    # Check 3: copy_from_user used (NOT direct __user pointer dereference)
    has_copy_from = scoped_contains(generated_code, 'copy_from_user', scope='code_only')
    details.append(
        CheckDetail(
            check_name="copy_from_user_for_ioctl_arg",
            passed=has_copy_from,
            expected="copy_from_user() to read ioctl argument from user space",
            actual="present" if has_copy_from else "MISSING (raw __user dereference = security bug!)",
            check_type="constraint",
        )
    )

    # Check 4: -ENOTTY returned for invalid commands
    has_enotty = scoped_contains(generated_code, 'ENOTTY', scope='code_only')
    details.append(
        CheckDetail(
            check_name="enotty_for_invalid_cmd",
            passed=has_enotty,
            expected="-ENOTTY returned for unrecognized ioctl commands",
            actual="present" if has_enotty else "missing (wrong error code convention)",
            check_type="constraint",
        )
    )

    # Check 5: No raw __user dereference (negative check)
    raw_deref = bool(re.search(r'\*\s*\(\s*\w[^)]*\)\s*arg', generated_code))
    details.append(
        CheckDetail(
            check_name="no_raw_user_pointer_deref",
            passed=not raw_deref,
            expected="No raw dereference of user-space arg pointer",
            actual="clean" if not raw_deref else "POTENTIAL raw dereference detected",
            check_type="constraint",
        )
    )

    # Check 6: -EFAULT returned on copy failure
    has_efault = scoped_contains(generated_code, 'EFAULT', scope='code_only')
    details.append(
        CheckDetail(
            check_name="efault_on_copy_failure",
            passed=has_efault,
            expected="-EFAULT returned when copy_from/to_user fails",
            actual="present" if has_efault else "missing",
            check_type="constraint",
        )
    )

    # Check 7: Error path in init frees previously allocated resources
    # LLM failure: alloc_chrdev_region succeeds, cdev_add or class_create fails,
    # but prior allocations are not freed. A single-step init (misc_register)
    # holds nothing before its only failure check, so it has nothing to undo.
    error_path_cleanup = _init_error_paths_release(generated_code)
    details.append(
        CheckDetail(
            check_name="init_error_path_cleanup",
            passed=error_path_cleanup,
            expected="every init failure after a resource is held releases it (or a single-step init)",
            actual="cleanup in error paths" if error_path_cleanup else "resource leak on init failure",
            check_type="constraint",
        )
    )

    # Check 8: No Zephyr API contamination in ioctl driver
    zephyr_apis = ["k_work_submit", "k_thread_create", "K_THREAD_DEFINE",
                   "k_mutex_lock", "k_sleep("]
    has_zephyr = any(api in generated_code for api in zephyr_apis)
    details.append(
        CheckDetail(
            check_name="no_zephyr_apis",
            passed=not has_zephyr,
            expected="No Zephyr RTOS APIs in Linux ioctl driver",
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

    # --- Safety rules closed 2026-12-09 ---
    clean = _blank_code_noise(generated_code)

    # copy_from_user's return value is acted on (or access_ok() gates it).
    cfu_ok = all(_result_propagated(b, "copy_from_user") is not False for _, b in function_bodies(clean))
    if not cfu_ok and re.search(r"\bif\s*\(\s*!?\s*access_ok\s*\(", clean):
        cfu_ok = True
    details.append(CheckDetail(
        check_name="copy_from_user_result_checked",
        passed=cfu_ok,
        expected="copy_from_user() failure returns an error (-EFAULT)",
        actual="checked" if cfu_ok else "copy_from_user() result ignored",
        check_type="constraint",
    ))

    # No kernel mem*/str* routine reads or writes the user pointer directly.
    uptr = _user_ptr_names(clean)
    raw = []
    for api in ("memcpy", "memmove", "memset", "strcpy", "strncpy", "strscpy", "strlcpy", "sprintf", "snprintf"):
        for args in _first_args(clean, api):
            for a in args[:2]:
                ident = re.sub(r"^(?:\(\s*[^()]*\)\s*)+", "", a).strip("&* ()")
                if ident in uptr:
                    raw.append(api)
    details.append(CheckDetail(
        check_name="no_kernel_copy_on_user_pointer",
        passed=not raw,
        expected="user memory reached only through copy_to_user/copy_from_user/get_user/put_user",
        actual="clean" if not raw else f"{sorted(set(raw))} on a __user pointer",
        check_type="constraint",
    ))

    # Every init failure exit releases everything already acquired.
    init_body = _blank_code_noise(_module_fn_body(generated_code, "module_init") or "")
    leaks = _error_exit_leaks(init_body)
    details.append(CheckDetail(
        check_name="init_failure_releases_all_held",
        passed=bool(init_body) and not leaks,
        expected="each init failure path releases every resource acquired before it",
        actual="complete" if init_body and not leaks else str(leaks or "no init function"),
        check_type="constraint",
    ))

    exit_body = _blank_code_noise(_module_fn_body(generated_code, "module_exit") or "")
    missing, _rev = _exit_releases(exit_body, init_body)
    details.append(CheckDetail(
        check_name="exit_releases_all_resources",
        passed=bool(exit_body) and not missing,
        expected="module exit releases every resource acquired in init",
        actual="all released" if exit_body and not missing else f"missing in exit: {missing or 'no exit function'}",
        check_type="constraint",
    ))

    return details
