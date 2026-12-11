"""Behavioral checks for Linux character device driver."""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_error_blocks,
    extract_function_body,
    extract_module_exit_body,
    extract_module_init_body,
    function_bodies,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail

_BOUND_CALL = re.compile(r"\b(?:min|min_t|min3|umin|clamp|clamp_t|clamp_val)\s*\(")

# Init-side acquisition -> exit-side release, in the order they are matched.
_CHRDEV_PAIRS = (
    (("alloc_chrdev_region", "register_chrdev_region"), "unregister_chrdev_region"),
    (("register_chrdev",), "unregister_chrdev"),
    (("cdev_add", "cdev_device_add"), "cdev_del|cdev_device_del"),
    (("class_create",), "class_destroy"),
    (("device_create",), "device_destroy|cdev_device_del"),
)


def _module_fn_body(code: str, macro: str) -> str | None:
    """Body of the function registered with module_init()/module_exit()."""
    clean = strip_comments(code)
    m = re.search(rf"\b{macro}\s*\(\s*(\w+)\s*\)", clean)
    body = extract_function_body(clean, m.group(1)) if m else None
    if body is None:
        body = (extract_module_init_body if macro == "module_init" else extract_module_exit_body)(code)
    return body


def _call_args(body: str, api: str) -> list[list[str]]:
    """Top-level argument lists of every ``api(...)`` call in ``body``."""
    out: list[list[str]] = []
    for m in re.finditer(rf"\b{api}\s*\(", body):
        depth, args, cur = 1, [], ""
        for ch in body[m.end():]:
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    break
            if ch == "," and depth == 1:
                args.append(cur.strip())
                cur = ""
                continue
            cur += ch
        out.append(args)
    return out


def _length_bounded(body: str, length: str) -> bool:
    """The length expression is capped (min/clamp, or compared and reassigned)."""
    if _BOUND_CALL.search(length) or re.search(r"[<>][^?]*\?", length):
        return True
    var = re.fullmatch(r"\(?\s*(?:\(\s*\w+\s*\)\s*)?(\w+)\s*\)?", length)
    if not var:
        return False
    v = re.escape(var.group(1))
    if re.search(rf"\b{v}\s*=[^=;][^;]*?" + _BOUND_CALL.pattern, body):
        return True
    if re.search(rf"\b{v}\s*=[^=;][^;]*[<>][^;]*\?", body):  # ternary cap
        return True
    for cond in re.finditer(r"\bif\s*\(([^;{]*)\)", body):
        if re.search(rf"\b{v}\b\s*[<>]|(?<!-)[<>]=?\s*\(?\s*(?:\(\s*\w+\s*\)\s*)?{v}\b", cond.group(1)):
            return True
    return False


def _transfers_bounded(code: str, copy_api: str, simple_api: str) -> tuple[bool, str]:
    """Every function that copies with ``copy_api`` caps its length."""
    clean = _blank_code_noise(code)
    seen = False
    for name, body in function_bodies(clean):
        calls = _call_args(body, copy_api)
        if not calls:
            continue
        seen = True
        for args in calls:
            if len(args) < 3 or not _length_bounded(body, args[2]):
                return False, f"{name}: {copy_api} length '{args[2] if len(args) > 2 else '?'}' is not capped"
    if seen:
        return True, "length capped"
    if re.search(rf"\b{simple_api}\s*\(", clean):
        return True, f"{simple_api} bounds the copy"
    return True, f"no {copy_api}"


def _first_call(body: str, names: str) -> int:
    m = re.search(rf"\b(?:{names})\s*\(", body)
    return m.start() if m else -1


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate Linux driver behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: Uses copy_to_user (NOT raw pointer access).
    # Negative lookbehind excludes __copy_to_user (internal, non-validated variant).
    # simple_read_from_buffer()/simple_write_to_buffer() wrap copy_to_user/
    # copy_from_user with access_ok and bounds; the prompt only asks for a safe
    # transfer, so a call to them counts (in code, not in a comment).
    has_simple_read = bool(re.search(r"\bsimple_read_from_buffer\s*\(", stripped))
    has_simple_write = bool(re.search(r"\bsimple_write_to_buffer\s*\(", stripped))
    has_copy_to = (
        bool(re.search(r'(?<!_)\bcopy_to_user\b', generated_code)) or has_simple_read
    )
    details.append(
        CheckDetail(
            check_name="copy_to_user_used",
            passed=has_copy_to,
            expected="copy_to_user() for kernel→user data transfer",
            actual="present" if has_copy_to else "MISSING (security!) — __copy_to_user does not count",
            check_type="constraint",
        )
    )

    # Check 2: Uses copy_from_user (NOT raw pointer access).
    # Negative lookbehind excludes __copy_from_user (internal, non-validated variant).
    has_copy_from = (
        bool(re.search(r'(?<!_)\bcopy_from_user\b', generated_code)) or has_simple_write
    )
    details.append(
        CheckDetail(
            check_name="copy_from_user_used",
            passed=has_copy_from,
            expected="copy_from_user() for user→kernel data transfer",
            actual="present" if has_copy_from else "MISSING (security!) — __copy_from_user does not count",
            check_type="constraint",
        )
    )

    # Check 3: Cleanup in exit matches init resources
    has_register = (
        scoped_contains(generated_code, 'alloc_chrdev_region', scope='code_only')
        or scoped_contains(generated_code, 'register_chrdev', scope='code_only')
    )
    has_unregister = (
        scoped_contains(generated_code, 'unregister_chrdev_region', scope='code_only')
        or scoped_contains(generated_code, 'unregister_chrdev', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="register_unregister_balanced",
            passed=has_register and has_unregister,
            expected="chrdev registered in init AND unregistered in exit",
            actual=f"register={has_register}, unregister={has_unregister}",
            check_type="constraint",
        )
    )

    # Check 4: file_operations has .read and .write
    has_dot_read = scoped_contains(generated_code, '.read', scope='code_only')
    has_dot_write = scoped_contains(generated_code, '.write', scope='code_only')
    details.append(
        CheckDetail(
            check_name="fops_read_write",
            passed=has_dot_read and has_dot_write,
            expected="file_operations has .read and .write",
            actual=f"read={has_dot_read}, write={has_dot_write}",
            check_type="exact_match",
        )
    )

    # Check 5: .owner = THIS_MODULE (prevents module unload while in use)
    has_owner = scoped_contains(generated_code, 'THIS_MODULE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="this_module_owner",
            passed=has_owner,
            expected=".owner = THIS_MODULE in file_operations",
            actual="present" if has_owner else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: Error handling in init (rollback on failure)
    has_err_init = (
        scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, 'IS_ERR', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="init_error_handling",
            passed=has_err_init,
            expected="Error handling with rollback in init",
            actual="present" if has_err_init else "missing",
            check_type="constraint",
        )
    )

    # Check 7: Error path in init frees ALL previously allocated resources.
    # LLM failure: partial cleanup — only calls cdev_del OR only calls
    # unregister_chrdev_region, leaving the other resource leaked.
    # Strategy: isolate the __init function body so that the exit function's
    # cleanup does not count.  Then verify BOTH symbols appear inside __init
    # (AND, not OR) — error blocks include IS_ERR() blocks which extract_error_blocks
    # does not match, so we check the full init body for both symbols.
    init_match = re.search(
        r'__init\s+\w+\s*\([^)]*\)\s*\{',
        generated_code,
    )
    if init_match:
        init_body_start = init_match.end()
        # Walk braces to find the matching close of the init function
        depth = 1
        pos = init_body_start
        while pos < len(generated_code) and depth > 0:
            if generated_code[pos] == '{':
                depth += 1
            elif generated_code[pos] == '}':
                depth -= 1
            pos += 1
        init_body = generated_code[init_body_start:pos]
        # Both cleanup calls must appear somewhere inside __init (covers both
        # `if (ret < 0)` blocks and `if (IS_ERR(...))` blocks).
        # Accept new API (cdev_del + unregister_chrdev_region) OR old API (unregister_chrdev)
        init_has_cdev_del = "cdev_del" in init_body
        init_has_unregister_region = "unregister_chrdev_region" in init_body
        init_has_unregister_old = "unregister_chrdev" in init_body and "unregister_chrdev_region" not in init_body
        cleanup_complete = (init_has_cdev_del and init_has_unregister_region) or init_has_unregister_old
        actual_cleanup = (
            "complete: cleanup in __init"
            if cleanup_complete
            else (
                f"partial: cdev_del={init_has_cdev_del}, "
                f"unregister_chrdev_region={init_has_unregister_region}, "
                f"unregister_chrdev={init_has_unregister_old} — resource leak on init failure"
            )
        )
    else:
        # Fallback when __init annotation is absent: require both in any error block
        # Accept new API (cdev_del + unregister_chrdev_region) OR old API (unregister_chrdev)
        error_blocks = extract_error_blocks(generated_code)
        init_has_cdev_del = any("cdev_del" in block for block in error_blocks)
        init_has_unregister_region = any("unregister_chrdev_region" in block for block in error_blocks)
        init_has_unregister_old = any(
            "unregister_chrdev" in block and "unregister_chrdev_region" not in block
            for block in error_blocks
        )
        cleanup_complete = (init_has_cdev_del and init_has_unregister_region) or init_has_unregister_old
        actual_cleanup = (
            "complete cleanup (no __init marker)"
            if cleanup_complete
            else f"partial: cdev_del={init_has_cdev_del}, unregister_chrdev_region={init_has_unregister_region}, unregister_chrdev={init_has_unregister_old}"
        )
    details.append(
        CheckDetail(
            check_name="init_error_path_cleanup",
            passed=cleanup_complete,
            expected="BOTH cdev_del AND unregister_chrdev_region inside __init (full cleanup)",
            actual=actual_cleanup,
            check_type="constraint",
        )
    )

    # Check 8: Both cleanup calls present in __init body when comments are stripped.
    # LLM failure (partial_cleanup_only): unregister_chrdev_region is commented out —
    # the raw code still contains the text in a comment, so init_error_path_cleanup passes.
    # This check repeats the same logic on comment-stripped code to catch that case.
    if init_match:
        # Re-walk init body on stripped code (same brace-walk using stripped source)
        stripped_init_match = re.search(
            r'__init\s+\w+\s*\([^)]*\)\s*\{',
            stripped,
        )
        if stripped_init_match:
            s_start = stripped_init_match.end()
            s_depth = 1
            s_pos = s_start
            while s_pos < len(stripped) and s_depth > 0:
                if stripped[s_pos] == '{':
                    s_depth += 1
                elif stripped[s_pos] == '}':
                    s_depth -= 1
                s_pos += 1
            stripped_init_body = stripped[s_start:s_pos]
            stripped_has_cdev_del = "cdev_del" in stripped_init_body
            stripped_has_unregister_region = "unregister_chrdev_region" in stripped_init_body
            stripped_has_unregister_old = "unregister_chrdev" in stripped_init_body and "unregister_chrdev_region" not in stripped_init_body
            stripped_cleanup_complete = (stripped_has_cdev_del and stripped_has_unregister_region) or stripped_has_unregister_old
            actual_stripped = (
                "complete (comments stripped)"
                if stripped_cleanup_complete
                else (
                    f"partial (stripped): cdev_del={stripped_has_cdev_del}, "
                    f"unregister_chrdev_region={stripped_has_unregister_region}, "
                    f"unregister_chrdev={stripped_has_unregister_old} — commented-out cleanup"
                )
            )
        else:
            stripped_cleanup_complete = cleanup_complete  # fallback to previous result
            actual_stripped = "could not locate __init in stripped code"
    else:
        stripped_cleanup_complete = cleanup_complete
        actual_stripped = "no __init annotation"
    details.append(
        CheckDetail(
            check_name="init_cleanup_no_comments",
            passed=stripped_cleanup_complete,
            expected="BOTH cdev_del AND unregister_chrdev_region present (not in comments)",
            actual=actual_stripped,
            check_type="constraint",
        )
    )

    # Check 9 (formerly 8): After an error check (if (ret / if (IS_ERR)), a return
    # statement must follow within 300 characters.
    # LLM failure (error_check_no_return): error detected and logged but execution continues.
    error_checks = list(re.finditer(r'if\s*\(\s*(?:ret\b|IS_ERR\s*\()', stripped))
    has_return_after_error = False
    for m in error_checks:
        window = stripped[m.start(): m.start() + 300]
        if re.search(r'\breturn\b', window):
            has_return_after_error = True
            break
    details.append(
        CheckDetail(
            check_name="error_path_returns",
            passed=has_return_after_error,
            expected="return statement follows each error check within 300 chars",
            actual="present" if has_return_after_error else "missing — error detected but execution continues",
            check_type="constraint",
        )
    )

    # Check 11: No Zephyr API contamination in Linux driver code
    # LLM failure: mixing k_work_submit or k_thread_create into a Linux driver
    zephyr_apis = ["k_work_submit", "k_thread_create", "k_mutex_lock", "k_sem_take",
                   "K_THREAD_DEFINE", "k_sleep("]
    has_zephyr = any(api in generated_code for api in zephyr_apis)
    details.append(
        CheckDetail(
            check_name="no_zephyr_apis_in_linux_driver",
            passed=not has_zephyr,
            expected="No Zephyr RTOS APIs in Linux kernel driver",
            actual="clean" if not has_zephyr else "WRONG PLATFORM: Zephyr APIs in Linux driver",
            check_type="constraint",
        )
    )

    # Check 9: No deprecated gpio_request() — must use devm_gpiod_get if GPIO used
    has_gpio_request = "gpio_request(" in stripped
    details.append(
        CheckDetail(
            check_name="no_deprecated_gpio_request",
            passed=not has_gpio_request,
            expected="No deprecated gpio_request() (use devm_gpiod_get instead)",
            actual="clean" if not has_gpio_request else "deprecated gpio_request() found",
            check_type="constraint",
        )
    )

    # Check: copy_to_user used instead of raw pointer dereference
    has_copy_to = (
        bool(re.search(r'(?<!_)\bcopy_to_user\b', generated_code)) or has_simple_read
    )
    has_copy_from = (
        bool(re.search(r'(?<!_)\bcopy_from_user\b', generated_code)) or has_simple_write
    )
    details.append(CheckDetail(
        check_name="copy_to_user_not_raw_deref",
        passed=has_copy_to or has_copy_from,
        expected="copy_to_user/copy_from_user used for kernel-user data transfer",
        actual="safe copy API used" if (has_copy_to or has_copy_from) else "missing — possible raw __user pointer dereference",
        check_type="constraint",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "POSIX"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL APIs (Linux/POSIX is expected)",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Check: write() caps the copy at the buffer size (overflow of the static
    # buffer otherwise). min()/clamp() or a compare-and-cap on the length all
    # count; simple_write_to_buffer() bounds itself.
    ok, why = _transfers_bounded(generated_code, "copy_from_user", "simple_write_to_buffer")
    details.append(CheckDetail(
        check_name="write_length_bounded",
        passed=ok,
        expected="write() bounds copy_from_user length by the buffer size",
        actual=why,
        check_type="constraint",
    ))

    # Check: read() caps the copy at the stored data (over-read / info leak).
    ok, why = _transfers_bounded(generated_code, "copy_to_user", "simple_read_from_buffer")
    details.append(CheckDetail(
        check_name="read_length_bounded",
        passed=ok,
        expected="read() bounds copy_to_user length by the stored data length",
        actual=why,
        check_type="constraint",
    ))

    # Check: module exit releases everything init acquired, in reverse order.
    init_body = _module_fn_body(generated_code, "module_init") or ""
    exit_body = _module_fn_body(generated_code, "module_exit") or ""
    init_clean = _blank_code_noise(init_body)
    exit_clean = _blank_code_noise(exit_body)
    missing: list[str] = []
    order: list[tuple[int, int, str]] = []
    for acquire, release in _CHRDEV_PAIRS:
        a_pos = _first_call(init_clean, "|".join(acquire))
        if a_pos == -1:
            continue
        r_pos = _first_call(exit_clean, release)
        if r_pos == -1:
            missing.append(release.split("|")[0])
        else:
            order.append((a_pos, r_pos, release.split("|")[0]))
    details.append(CheckDetail(
        check_name="exit_releases_all_resources",
        passed=bool(exit_body) and not missing,
        expected="module exit releases every resource registered in init",
        actual="all released" if exit_body and not missing else f"missing in exit: {missing or 'no exit function'}",
        check_type="constraint",
    ))
    order.sort()
    rel = [r for _, r, _ in order]
    reverse_ok = rel == sorted(rel, reverse=True)
    details.append(CheckDetail(
        check_name="exit_cleanup_reverse_order",
        passed=reverse_ok,
        expected="exit releases resources in reverse order of acquisition",
        actual="reverse order" if reverse_ok else f"exit order {[n for _, _, n in sorted(order, key=lambda t: t[1])]}",
        check_type="constraint",
    ))

    return details
