"""Behavioral checks for linux-driver-010 (IRQ-safe locking).

Validates that the ring buffer is protected by ``spin_lock_irqsave`` in
BOTH the IRQ handler AND the read() syscall path, and that paired
``spin_unlock_irqrestore`` calls appear with a flags argument.

Failure modes covered:
  - Plain spin_lock/unlock (no IRQ disable) — race when read() is
    preempted by the IRQ on the same CPU.
  - Mutex-based locking — ILLEGAL in hardirq context.
  - Missing wake_up after enqueue — reader stays blocked forever.
  - Missing wait_event_interruptible — read() busy-spins.
"""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    extract_module_init_body,
    has_api_call,
    scoped_contains,
    sleepable_calls_in_atomic_ctx,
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
        stmt_start = max(
            body.rfind(";", 0, m.start()),
            body.rfind("{", 0, m.start()),
            body.rfind("}", 0, m.start()),
        )
        prefix = body[stmt_start + 1 : m.start()]
        if re.search(r"\breturn\b", prefix):
            continue
        cond = re.search(r"\b(?:if|while)\s*\(", prefix)
        if cond:
            close = _matching_paren(body, stmt_start + 1 + cond.end() - 1)
            if _error_exit(_branch_after(body, close), None):
                continue
            return False
        lhs = re.search(
            r"([A-Za-z_][\w\.\->\[\]]*)\s*=\s*(?:\(\s*\w+\s*\*?\s*\)\s*)?$", prefix
        )
        if not lhs:
            return False
        var = re.sub(r"\s+", "", lhs.group(1))
        rest = body[call_end + 1 :]
        ok = False
        for c in re.finditer(r"\bif\s*\(", rest):
            close = _matching_paren(rest, c.end() - 1)
            if re.search(
                rf"(?<![\w>.]){re.escape(var)}\b",
                re.sub(r"\s+", "", rest[c.end() : close]),
            ):
                if _error_exit(_branch_after(rest, close), var):
                    ok = True
                    break
        if not ok and re.search(rf"\breturn\s*\(?\s*{re.escape(var)}\s*\)?\s*;", rest):
            ok = True
        if not ok:
            return False
    return True


def _find_isr_body(code: str) -> str:
    """Extract the body of a function with return type irqreturn_t."""
    stripped = strip_comments(code)
    m = re.search(r"irqreturn_t\s+(\w+)\s*\([^)]*\)\s*\{", stripped)
    if not m:
        return ""
    body = extract_function_body(stripped, m.group(1))
    return body or ""


def _find_read_body(code: str) -> str:
    """Extract body of .read fop — the function assigned to file_operations.read."""
    stripped = strip_comments(code)
    # Match: .read = name,
    m = re.search(r"\.read\s*=\s*(\w+)\s*[,}]", stripped)
    if m:
        body = extract_function_body(stripped, m.group(1))
        if body:
            return body
    # Fallback: any function returning ssize_t with __user in signature.
    m = re.search(r"ssize_t\s+(\w+)\s*\([^)]*__user[^)]*\)\s*\{", stripped)
    if m:
        body = extract_function_body(stripped, m.group(1))
        if body:
            return body
    return ""


def _with_helpers(code: str, body: str, depth: int = 2) -> str:
    """``body`` followed by the bodies of the file's functions it calls,
    followed recursively up to ``depth`` levels (read() popping through a
    locked ``ring_try_pop()`` helper takes the lock on read()'s path)."""
    stripped = strip_comments(code)
    defined = {m.group(1) for m in re.finditer(r"\b(\w+)\s*\([^;{)]*\)\s*\{", stripped)}
    parts, seen, frontier = [body], set(), [body]
    for _ in range(depth):
        nxt = []
        for text in frontier:
            for name in re.findall(r"\b(\w+)\s*\(", text):
                if name in defined and name not in seen:
                    seen.add(name)
                    helper = extract_function_body(stripped, name)
                    if helper:
                        parts.append(helper)
                        nxt.append(helper)
        frontier = nxt
    return "\n".join(parts)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)
    isr_body = _find_isr_body(generated_code)
    read_body = _find_read_body(generated_code)
    read_path = _with_helpers(generated_code, read_body) if read_body else ""
    init_body = extract_module_init_body(generated_code) or ""

    # 1. spinlock_t field declared (not mutex).
    has_spinlock_field = bool(re.search(r"\bspinlock_t\s+\w+\s*;", stripped))
    details.append(
        CheckDetail(
            check_name="spinlock_t_declared",
            passed=has_spinlock_field,
            expected="spinlock_t field declared in per-device struct",
            actual="present" if has_spinlock_field else "missing",
            check_type="constraint",
        )
    )

    # 2. No mutex taken in the IRQ handler (mutex_lock in hardirq is a BUG —
    # it may sleep). A mutex elsewhere, e.g. guarding a global device list in
    # probe()/remove(), is fine; whether read() uses irqsave is checked below.
    has_mutex = has_api_call(isr_body, "mutex_lock") or has_api_call(
        isr_body, "mutex_trylock"
    )
    details.append(
        CheckDetail(
            check_name="no_mutex_for_irq_shared_state",
            passed=not has_mutex,
            expected="No mutex taken in the IRQ handler; mutex_lock in hardirq context is illegal",
            actual="clean" if not has_mutex else "WRONG: mutex in IRQ-shared path",
            check_type="constraint",
        )
    )

    # 3. ISR uses spin_lock_irqsave + spin_unlock_irqrestore with flags.
    isr_uses_irqsave = has_api_call(isr_body, "spin_lock_irqsave")
    isr_uses_irqrestore = has_api_call(isr_body, "spin_unlock_irqrestore")
    details.append(
        CheckDetail(
            check_name="isr_uses_spin_lock_irqsave",
            passed=isr_uses_irqsave and isr_uses_irqrestore,
            expected="hardirq handler uses spin_lock_irqsave / spin_unlock_irqrestore",
            actual=f"lock_irqsave={isr_uses_irqsave}, unlock_irqrestore={isr_uses_irqrestore}",
            check_type="constraint",
        )
    )

    # 4. read() uses spin_lock_irqsave + spin_unlock_irqrestore, NOT plain spin_lock.
    # read() itself or a helper it calls (two levels) takes the lock.
    read_uses_irqsave = has_api_call(read_path, "spin_lock_irqsave")
    read_uses_irqrestore = has_api_call(read_path, "spin_unlock_irqrestore")
    details.append(
        CheckDetail(
            check_name="read_uses_spin_lock_irqsave",
            passed=read_uses_irqsave and read_uses_irqrestore,
            expected="read() uses spin_lock_irqsave — plain spin_lock races on same-CPU IRQ",
            actual=f"lock_irqsave={read_uses_irqsave}, unlock_irqrestore={read_uses_irqrestore}",
            check_type="constraint",
        )
    )

    # 5. read() does NOT use plain spin_lock()/spin_unlock() on the shared state.
    read_has_plain_lock = bool(re.search(r"\bspin_lock\s*\(", read_path))
    details.append(
        CheckDetail(
            check_name="read_no_plain_spin_lock",
            passed=not read_has_plain_lock,
            expected="read() must NOT use plain spin_lock() — needs IRQ-disabling variant",
            actual="clean"
            if not read_has_plain_lock
            else "WRONG: plain spin_lock on IRQ-shared data",
            check_type="constraint",
        )
    )

    # 6. ISR body contains no sleepable calls (copy_to_user, msleep, mutex_lock,
    # kmalloc, etc.). sleepable_calls_in_atomic_ctx exists for exactly this.
    isr_sleepable = sleepable_calls_in_atomic_ctx(isr_body)
    details.append(
        CheckDetail(
            check_name="isr_no_sleepable_calls",
            passed=len(isr_sleepable) == 0,
            expected="hardirq handler body has no sleepable calls",
            actual="clean"
            if not isr_sleepable
            else f"forbidden in ISR: {isr_sleepable}",
            check_type="constraint",
        )
    )

    # 7. wake_up_interruptible (or wake_up) called in ISR after enqueue.
    isr_wakes = has_api_call(isr_body, "wake_up_interruptible") or has_api_call(
        isr_body, "wake_up"
    )
    details.append(
        CheckDetail(
            check_name="isr_wakes_readers",
            passed=isr_wakes,
            expected="hardirq handler wakes waiters after enqueue",
            actual="present" if isr_wakes else "missing — reader will block forever",
            check_type="constraint",
        )
    )

    # 8. read() uses wait_event_interruptible (or similar blocking helper).
    read_waits = has_api_call(read_body, "wait_event_interruptible") or has_api_call(
        read_body, "wait_event"
    )
    details.append(
        CheckDetail(
            check_name="read_uses_wait_event",
            passed=read_waits,
            expected="read() blocks via wait_event_interruptible",
            actual="present" if read_waits else "missing — read() would busy-spin",
            check_type="constraint",
        )
    )

    # 9. spin_lock_init called in probe to initialize the lock.
    probe_inits_lock = has_api_call(init_body, "spin_lock_init") or has_api_call(
        stripped, "DEFINE_SPINLOCK"
    )
    details.append(
        CheckDetail(
            check_name="spin_lock_init_called",
            passed=probe_inits_lock,
            expected="spin_lock_init(&lock) called in probe (or DEFINE_SPINLOCK used)",
            actual="present" if probe_inits_lock else "missing",
            check_type="constraint",
        )
    )

    # 10. init_waitqueue_head called in probe.
    probe_inits_wq = has_api_call(init_body, "init_waitqueue_head") or scoped_contains(
        generated_code, "DECLARE_WAIT_QUEUE_HEAD", scope="code_only"
    )
    details.append(
        CheckDetail(
            check_name="waitqueue_initialized",
            passed=probe_inits_wq,
            expected="init_waitqueue_head() called in probe",
            actual="present"
            if probe_inits_wq
            else "missing — wake_up on uninit wq is UB",
            check_type="constraint",
        )
    )

    # 11. copy_to_user used in read() (not outside of it, which would be wrong
    # context — but at minimum it must be present).
    read_has_copy = has_api_call(read_body, "copy_to_user")
    details.append(
        CheckDetail(
            check_name="read_uses_copy_to_user",
            passed=read_has_copy,
            expected="read() uses copy_to_user to transfer byte",
            actual="present" if read_has_copy else "missing",
            check_type="constraint",
        )
    )

    # 12. No cross-platform APIs.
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

    # --- Safety rules closed 2026-12-09 ---
    clean = _blank_code_noise(generated_code)
    rd = re.search(r"\.read\s*=\s*&?\s*(\w+)", clean)
    read_body = (extract_function_body(clean, rd.group(1)) if rd else None) or ""

    # read() sleeps interruptibly and honours a signal (no pop from an empty ring).
    interruptible = bool(
        re.search(r"\bwait_event_interruptible\w*\s*\(", read_body)
    ) and not re.search(r"\bwait_event(?:_timeout)?\s*\(", read_body)
    details.append(
        CheckDetail(
            check_name="read_waits_interruptibly",
            passed=interruptible,
            expected="read() blocks with wait_event_interruptible*(), not an uninterruptible wait",
            actual="interruptible"
            if interruptible
            else "uninterruptible or missing wait in read()",
            check_type="constraint",
        )
    )
    waits = [
        m.group(0).rstrip("( ")
        for m in re.finditer(r"\bwait_event_interruptible\w*\s*\(", read_body)
    ]
    sig_ok = bool(waits) and all(_result_propagated(read_body, w) for w in set(waits))
    details.append(
        CheckDetail(
            check_name="read_returns_on_signal",
            passed=sig_ok,
            expected="a non-zero wait_event_interruptible() result is returned (-ERESTARTSYS)",
            actual="propagated"
            if sig_ok
            else "signal ignored: read continues on an empty ring",
            check_type="constraint",
        )
    )

    # Traditional IRQ lifecycle: request_irq() + explicit free_irq() in remove(),
    # before the state the handler touches is unmapped or freed.
    rm = re.search(r"\.remove(?:_new)?\s*=\s*&?\s*(\w+)", clean)
    rm_body = (extract_function_body(clean, rm.group(1)) if rm else None) or ""
    non_devm = bool(
        re.search(r"(?<!devm_)\brequest_(?:threaded_)?irq\s*\(", clean)
    ) and not re.search(r"\bdevm_request_(?:threaded_)?irq\s*\(", clean)
    fi = re.search(r"\bfree_irq\s*\(", rm_body)
    details.append(
        CheckDetail(
            check_name="irq_non_devm_freed_in_remove",
            passed=non_devm and bool(fi),
            expected="request_irq() (non-devm) and free_irq() in remove()",
            actual=f"non_devm={non_devm}, free_irq_in_remove={bool(fi)}",
            check_type="constraint",
        )
    )
    teardown = [
        m.start()
        for m in re.finditer(
            r"\b(?:iounmap|kfree|put_device|kref_put|vfree)\s*\(", rm_body
        )
    ]
    irq_first = bool(fi) and all(fi.start() < t for t in teardown)
    details.append(
        CheckDetail(
            check_name="free_irq_before_state_teardown",
            passed=irq_first,
            expected="free_irq() before iounmap()/kfree() of the state the handler uses",
            actual="IRQ freed first"
            if irq_first
            else "state torn down while the IRQ can still fire",
            check_type="constraint",
        )
    )
    cdev_added = bool(re.search(r"\bcdev(?:_device)?_add\s*\(", clean))
    cdev_gone = not cdev_added or bool(
        re.search(r"\bcdev(?:_device)?_del\s*\(", rm_body)
    )
    details.append(
        CheckDetail(
            check_name="remove_deletes_cdev",
            passed=cdev_gone,
            expected="remove() deletes the cdev that probe added",
            actual="deleted" if cdev_gone else "cdev left registered after remove()",
            check_type="constraint",
        )
    )

    return details
