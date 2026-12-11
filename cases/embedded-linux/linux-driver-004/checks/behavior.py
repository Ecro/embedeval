"""Behavioral checks for interrupt-driven character device driver."""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_error_blocks,
    extract_function_body,
    extract_module_exit_body,
    extract_module_init_body,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail
from embedeval.check_utils import strip_comments


_LOCK = re.compile(r"\bspin_lock(?:_irqsave|_irq|_bh)?\s*\(")
_UNLOCK = re.compile(r"\bspin_unlock(?:_irqrestore|_irq|_bh)?\s*\(")
_SLEEPING = re.compile(
    r"\b(?:wait_event\w*|msleep\w*|ssleep|usleep_range\w*|schedule\w*|mutex_lock\w*"
    r"|down|down_interruptible|down_killable|wait_for_completion\w*|copy_to_user"
    r"|copy_from_user|vmalloc)\s*\("
)


def _module_fn_body(code: str, macro: str) -> str | None:
    """Body of the function registered with module_init()/module_exit()."""
    clean = strip_comments(code)
    m = re.search(rf"\b{macro}\s*\(\s*(\w+)\s*\)", clean)
    body = extract_function_body(clean, m.group(1)) if m else None
    if body is None:
        body = (
            extract_module_init_body
            if macro == "module_init"
            else extract_module_exit_body
        )(code)
    return body


def _irq_handlers(clean: str) -> list[str]:
    """Bodies of the hard-IRQ handlers passed to request_irq/request_threaded_irq."""
    names = re.findall(
        r"\b(?:devm_)?request(?:_threaded)?_irq\s*\((?:[^,]*,){1,2}?\s*&?\s*(\w+)\s*,",
        clean,
    )
    names = [n for n in names if n not in ("NULL", "irq_num", "irq")]
    if not names:
        names = re.findall(r"\birqreturn_t\s+(\w+)\s*\(", clean)
    bodies = [extract_function_body(clean, n) for n in dict.fromkeys(names)]
    return [b for b in bodies if b]


def _file_scope_names(clean: str) -> set[str]:
    """Names declared at file scope (outside every brace pair)."""
    depth = 0
    top = []
    for ch in clean:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        top.append(ch if depth == 0 else " ")
    return set(re.findall(r"\b([A-Za-z_]\w*)\s*(?:=[^=]|;|\[|,|\))", "".join(top)))


def _helper_state(clean: str, helper: str) -> list[str]:
    """Shared state a condition helper reads: file-scope variables and struct
    members (``->x`` / ``.x``) named in its body, minus the lock objects it
    takes and the functions it calls."""
    body = extract_function_body(clean, helper)
    if body is None:
        return []
    globals_ = _file_scope_names(clean)
    locks = set(
        re.findall(
            r"\bspin_(?:un)?lock\w*\s*\(\s*&?\s*(?:\w+\s*(?:->|\.)\s*)*(\w+)", body
        )
    )
    names: list[str] = []
    for m in re.finditer(r"(->|\.)?\s*\b([A-Za-z_]\w*)\b(\s*\()?", body):
        member, ident, called = m.group(1), m.group(2), m.group(3)
        if called or ident in locks or ident in names:
            continue
        if member or ident in globals_:
            names.append(ident)
    return names


def _ready_flags(clean: str) -> list[str]:
    """Identifiers in the wait_event*() condition (the data-ready flag).

    A condition that calls a helper defined in the file (a locked
    ``mydev_data_ready()``) contributes the shared state that helper reads."""
    flags: list[str] = []
    skip = ("READ_ONCE", "atomic_read", "test_bit", "true", "false", "NULL")
    for m in re.finditer(r"\bwait_event\w*\s*\(\s*[^,]+,(.*?)\)\s*[;)]", clean, re.S):
        for ident in re.findall(r"\b([A-Za-z_]\w*)\b", m.group(1)):
            if ident in skip:
                continue
            for name in _helper_state(clean, ident) or [ident]:
                if name not in flags:
                    flags.append(name)
    return flags


def _flag_write(body: str, flags: list[str], clearing: bool | None) -> int:
    """Offset of the first write to a ready flag (set, clear, or either)."""
    best = -1
    for f in flags:
        fe = re.escape(f)
        pats = []
        zero = r"(?:0|false)\b"
        if clearing is None:
            pats = [
                rf"\b{fe}\s*=[^=]",
                rf"\b(?:WRITE_ONCE|atomic_set|atomic_xchg|xchg)\s*\(\s*&?\s*{fe}\b",
                rf"\b\w*(?:set|clear)_bit\s*\([^;]*\b{fe}\b",
            ]
        elif clearing:
            pats = [
                rf"\b{fe}\s*=\s*{zero}",
                rf"\b(?:WRITE_ONCE|atomic_set|atomic_xchg|xchg)\s*\(\s*&?\s*{fe}\s*,\s*{zero}",
                rf"\b\w*clear_bit\s*\([^;]*\b{fe}\b",
                rf"\batomic_dec\w*\s*\(\s*&\s*{fe}\b",
            ]
        for p in pats:
            m = re.search(p, body)
            if m and (best == -1 or m.start() < best):
                best = m.start()
    return best


def _bracketed_by_lock(body: str, pos: int) -> bool:
    return any(m.start() < pos for m in _LOCK.finditer(body)) and any(
        m.start() > pos for m in _UNLOCK.finditer(body)
    )


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate IRQ char device behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: free_irq called in exit (balances request_irq in init)
    has_free_irq = scoped_contains(generated_code, "free_irq", scope="code_only")
    details.append(
        CheckDetail(
            check_name="free_irq_in_exit",
            passed=has_free_irq,
            expected="free_irq() called in module_exit to balance request_irq",
            actual="present" if has_free_irq else "MISSING (IRQ leak on unload!)",
            check_type="constraint",
        )
    )

    # Check 2: spin_lock used in IRQ handler (not mutex — mutex can sleep)
    has_spinlock = scoped_contains(
        generated_code, "spin_lock", scope="code_only"
    ) or scoped_contains(generated_code, "DEFINE_SPINLOCK", scope="code_only")
    details.append(
        CheckDetail(
            check_name="spinlock_in_irq_handler",
            passed=has_spinlock,
            expected="spin_lock used in IRQ handler (mutex cannot be used in IRQ context)",
            actual="present"
            if has_spinlock
            else "MISSING or using mutex (sleep in IRQ!)",
            check_type="constraint",
        )
    )

    # Check 3: wait_event_interruptible used in read (blocks until IRQ fires)
    has_wait_event = scoped_contains(
        generated_code, "wait_event_interruptible", scope="code_only"
    )
    details.append(
        CheckDetail(
            check_name="wait_event_interruptible_in_read",
            passed=has_wait_event,
            expected="wait_event_interruptible() in read() for blocking wait",
            actual="present" if has_wait_event else "missing (busy-poll or no wait?)",
            check_type="constraint",
        )
    )

    # Check 4: wake_up_interruptible called from IRQ handler
    has_wake_up = scoped_contains(
        generated_code, "wake_up_interruptible", scope="code_only"
    )
    details.append(
        CheckDetail(
            check_name="wake_up_interruptible_in_handler",
            passed=has_wake_up,
            expected="wake_up_interruptible() called from IRQ handler",
            actual="present" if has_wake_up else "MISSING (reader never unblocks!)",
            check_type="constraint",
        )
    )

    # Check 5: IRQ_HANDLED returned from handler (not IRQ_NONE or 0)
    has_irq_handled = scoped_contains(generated_code, "IRQ_HANDLED", scope="code_only")
    details.append(
        CheckDetail(
            check_name="irq_handled_returned",
            passed=has_irq_handled,
            expected="IRQ_HANDLED returned from IRQ handler",
            actual="present" if has_irq_handled else "missing",
            check_type="constraint",
        )
    )

    # Check 6: copy_to_user used (not direct pointer access in read)
    has_copy_to = scoped_contains(generated_code, "copy_to_user", scope="code_only")
    details.append(
        CheckDetail(
            check_name="copy_to_user_in_read",
            passed=has_copy_to,
            expected="copy_to_user() for kernel→user transfer in read()",
            actual="present" if has_copy_to else "MISSING (security!)",
            check_type="constraint",
        )
    )

    # Check 7: Error path in init frees previously allocated resources
    # LLM failure: alloc_chrdev_region succeeds, request_irq fails,
    # but cdev_del/unregister_chrdev_region NOT called before returning error
    error_blocks = extract_error_blocks(generated_code)
    error_path_cleanup = any(
        "unregister_chrdev_region" in block or "cdev_del" in block
        for block in error_blocks
    )
    # Canonical kernel style is `if (ret) goto err_cdev_del;` with the cleanup
    # under labels at the end of the function — the cleanup is then in no error
    # block at all. Accept it when an error branch jumps to a label whose body
    # does the unwinding.
    code_only = strip_comments(generated_code)
    for label in set(re.findall(r"goto\s+(\w+)\s*;", code_only)):
        section = re.search(
            rf"^{re.escape(label)}\s*:(.*?)(?=^\w+\s*:|\Z)",
            code_only,
            re.MULTILINE | re.DOTALL,
        )
        if section and (
            "cdev_del" in section.group(1)
            or "unregister_chrdev_region" in section.group(1)
        ):
            error_path_cleanup = True
            break
    details.append(
        CheckDetail(
            check_name="init_error_path_cleanup",
            passed=error_path_cleanup,
            expected="cdev_del/unregister_chrdev_region in init error paths",
            actual="cleanup in error paths"
            if error_path_cleanup
            else "resource leak on init failure",
            check_type="constraint",
        )
    )

    # Check 8: No Zephyr API contamination in Linux IRQ driver
    zephyr_apis = [
        "k_work_submit",
        "k_thread_create",
        "K_THREAD_DEFINE",
        "k_mutex_lock",
        "k_sleep(",
        "K_SPINLOCK_DEFINE",
    ]
    has_zephyr = any(api in generated_code for api in zephyr_apis)
    details.append(
        CheckDetail(
            check_name="no_zephyr_apis",
            passed=not has_zephyr,
            expected="No Zephyr RTOS APIs in Linux IRQ driver",
            actual="clean" if not has_zephyr else "WRONG PLATFORM: Zephyr APIs found",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace", "POSIX"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL APIs (Linux/POSIX is expected)",
            actual="clean"
            if not cross_plat
            else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    # --- Shared-flag protocol between the IRQ handler and read() ---
    clean = _blank_code_noise(generated_code)
    flags = _ready_flags(clean)
    handlers = _irq_handlers(clean)

    # Handler publishes data + flag under the spinlock, then wakes readers.
    pub_locked = False
    wake_after = False
    sleeps: list[str] = []
    for hb in handlers:
        set_pos = _flag_write(hb, flags, None)
        if set_pos != -1 and _bracketed_by_lock(hb, set_pos):
            pub_locked = True
        wake = re.search(r"\bwake_up\w*\s*\(", hb)
        if set_pos != -1 and wake and wake.start() > set_pos:
            wake_after = True
        sleeps += [m.group(0).rstrip("( ") for m in _SLEEPING.finditer(hb)]
    details.append(
        CheckDetail(
            check_name="irq_sets_flag_under_spinlock",
            passed=pub_locked,
            expected="IRQ handler sets the ready flag between spin_lock and spin_unlock",
            actual=f"flags={flags}, locked={pub_locked}",
            check_type="constraint",
        )
    )
    details.append(
        CheckDetail(
            check_name="irq_wakes_after_publishing",
            passed=wake_after,
            expected="wake_up_interruptible() after the flag/data are published",
            actual="wake after publish"
            if wake_after
            else "no wake-up after the flag is set",
            check_type="constraint",
        )
    )
    details.append(
        CheckDetail(
            check_name="no_sleep_in_irq_handler",
            passed=bool(handlers) and not sleeps,
            expected="no sleeping call (wait_event, msleep, mutex, copy_*_user) in the IRQ handler",
            actual="clean"
            if handlers and not sleeps
            else f"sleeping calls: {sleeps or 'handler not found'}",
            check_type="constraint",
        )
    )

    # read() consumes the flag (clears it) while holding the spinlock.
    rd = re.search(r"\.read\s*=\s*&?\s*(\w+)", clean)
    rbody = extract_function_body(clean, rd.group(1)) if rd else None
    clr = _flag_write(rbody or "", flags, True)
    details.append(
        CheckDetail(
            check_name="read_clears_ready_flag",
            passed=clr != -1,
            expected="read() clears the data-ready flag",
            actual="cleared" if clr != -1 else "flag never cleared in read()",
            check_type="constraint",
        )
    )
    details.append(
        CheckDetail(
            check_name="read_clears_flag_under_spinlock",
            passed=clr != -1 and _bracketed_by_lock(rbody or "", clr),
            expected="read() clears the flag / snapshots data inside spin_lock..spin_unlock",
            actual="locked"
            if clr != -1 and _bracketed_by_lock(rbody or "", clr)
            else "flag/data consumed without the lock",
            check_type="constraint",
        )
    )

    # module_exit frees the IRQ before the cdev goes away.
    exit_clean = _blank_code_noise(_module_fn_body(generated_code, "module_exit") or "")
    fi = re.search(r"\bfree_irq\s*\(", exit_clean)
    cd = re.search(r"\bcdev_del\s*\(", exit_clean)
    fi_first = bool(fi and cd and fi.start() < cd.start())
    details.append(
        CheckDetail(
            check_name="free_irq_before_cdev_del",
            passed=fi_first,
            expected="free_irq() before cdev_del() in module exit",
            actual="ordered" if fi_first else "free_irq missing or after cdev_del",
            check_type="constraint",
        )
    )

    return details
