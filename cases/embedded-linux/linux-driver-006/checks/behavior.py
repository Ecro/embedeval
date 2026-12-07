"""Behavioral checks for Linux ioctl driver with input validation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    extract_module_init_body,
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

    return details
