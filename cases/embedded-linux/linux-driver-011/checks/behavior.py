"""Behavioral checks for linux-driver-011 (deferred work via workqueue).

Validates:
  - work_struct field declared and initialised via INIT_WORK.
  - IRQ handler only acks + schedules, does NOT read frame registers
    itself, does NOT call printk/dev_info, does NOT sleep.
  - Worker function does the heavy I/O and emits the trace.
  - remove() calls cancel_work_sync (or flush_work) BEFORE freeing
    per-device state — otherwise worker UAFs.
"""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
    extract_module_exit_body,
    extract_module_init_body,
    has_api_call,
    scoped_contains,
    sleepable_calls_in_atomic_ctx,
    strip_comments,
    strip_string_literals,
)
from embedeval.models import CheckDetail


_REG_READ = re.compile(r"\b(?:read[bwlq](?:_relaxed)?|ioread(?:8|16|32|64)(?:be)?|__raw_read[bwlq])\s*\(")
_REG_WRITE = re.compile(r"\b(?:write[bwlq](?:_relaxed)?|iowrite(?:8|16|32|64)(?:be)?|__raw_write[bwlq])\s*\(")


def _hard_isrs(clean: str) -> list[str]:
    names = re.findall(r"\b(?:devm_)?request(?:_threaded)?_irq\s*\([^,]*,\s*&?\s*(\w+)\s*,", clean)
    names = [n for n in names if n != "NULL"] or re.findall(r"\birqreturn_t\s+(\w+)\s*\(", clean)
    bodies = [b for b in (extract_function_body(clean, n) for n in dict.fromkeys(names)) if b]
    # Fold in local helpers the handler calls (an ack done in frame_ack()).
    defined = dict(function_bodies(clean))
    out = []
    for b in bodies:
        extra = [defined[c] for c in dict.fromkeys(re.findall(r"\b(\w+)\s*\(", b)) if c in defined]
        out.append(b + "\n" + "\n".join(extra))
    return out


def _read_offsets(body: str) -> set[str]:
    """Register-offset tokens used by MMIO reads (``base + FRAME_REG`` -> FRAME_REG)."""
    out = set()
    for m in _REG_READ.finditer(body):
        depth, i = 1, m.end()
        while i < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[i], 0)
            i += 1
        arg = body[m.end() : i - 1]
        out |= set(re.findall(r"\+\s*\(?\s*([A-Za-z_]\w*|0x[0-9a-fA-F]+|\d+)", arg))
    return out


def _find_isr_body(code: str) -> str:
    stripped = strip_comments(code)
    m = re.search(r"irqreturn_t\s+(\w+)\s*\([^)]*\)\s*\{", stripped)
    if not m:
        return ""
    body = extract_function_body(stripped, m.group(1))
    return body or ""


def _with_local_helpers(code: str, name: str, body: str, depth: int = 2) -> str:
    """``body`` plus the bodies of file-local functions it calls (``depth`` levels).

    The worker may do its frame read and logging in a helper it calls
    (``frame_work_fn() -> frame_read()``); that is still the worker's context.
    """
    defined = dict(function_bodies(code))
    seen = {name}
    out, frontier = [body], [body]
    for _ in range(depth):
        nxt = []
        for b in frontier:
            for callee in dict.fromkeys(re.findall(r"\b(\w+)\s*\(", b)):
                if callee in defined and callee not in seen:
                    seen.add(callee)
                    nxt.append(defined[callee])
        out += nxt
        frontier = nxt
    return "\n".join(out)


def _find_worker_body(code: str) -> str:
    """Extract the body of the work_func_t target — the function passed
    to INIT_WORK or set as .func — with the local helpers it calls."""
    stripped = strip_comments(code)
    m = re.search(r"INIT_WORK\s*\(\s*[^,]+,\s*(\w+)\s*\)", stripped)
    if m:
        body = extract_function_body(stripped, m.group(1))
        if body:
            return _with_local_helpers(stripped, m.group(1), body)
    # Fallback: any ``static void name(struct work_struct *work)``.
    m = re.search(
        r"static\s+void\s+(\w+)\s*\(\s*struct\s+work_struct\s*\*\s*\w+\s*\)\s*\{",
        stripped,
    )
    if m:
        body = extract_function_body(stripped, m.group(1))
        if body:
            return _with_local_helpers(stripped, m.group(1), body)
    return ""


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)
    isr_body = _find_isr_body(generated_code)
    worker_body = _find_worker_body(generated_code)
    init_body = extract_module_init_body(generated_code) or ""
    exit_body = extract_module_exit_body(generated_code) or ""

    # 1. work_struct field declared (not delayed_work — prompt requires
    # the simplest one-shot worker).
    has_work_struct = bool(re.search(r"\bstruct\s+work_struct\s+\w+\s*;", stripped))
    details.append(
        CheckDetail(
            check_name="work_struct_field_declared",
            passed=has_work_struct,
            expected="struct work_struct field in per-device struct",
            actual="present" if has_work_struct else "missing",
            check_type="constraint",
        )
    )

    # 2. INIT_WORK called in probe.
    inits_work = has_api_call(init_body, "INIT_WORK")
    details.append(
        CheckDetail(
            check_name="init_work_called_in_probe",
            passed=inits_work,
            expected="INIT_WORK(&state->work, worker_fn) called in probe",
            actual="present" if inits_work else "missing",
            check_type="constraint",
        )
    )

    # 3. ISR uses schedule_work (or queue_work).
    isr_schedules = has_api_call(isr_body, "schedule_work") or has_api_call(
        isr_body, "queue_work"
    )
    details.append(
        CheckDetail(
            check_name="isr_schedules_work",
            passed=isr_schedules,
            expected="hardirq handler calls schedule_work / queue_work",
            actual="present" if isr_schedules else "missing",
            check_type="constraint",
        )
    )

    # 4. ISR contains no sleepable calls.
    isr_sleepable = sleepable_calls_in_atomic_ctx(isr_body)
    details.append(
        CheckDetail(
            check_name="isr_no_sleepable_calls",
            passed=len(isr_sleepable) == 0,
            expected="hardirq handler body has no sleepable calls",
            actual="clean" if not isr_sleepable else f"forbidden in ISR: {isr_sleepable}",
            check_type="constraint",
        )
    )

    # 5. ISR does NOT call printk/dev_info/pr_info itself — logging moves
    # to the worker. printk is technically IRQ-safe but the prompt
    # explicitly bans it in hardirq to force the deferral pattern.
    isr_logs = (
        has_api_call(isr_body, "printk")
        or has_api_call(isr_body, "pr_info")
        or has_api_call(isr_body, "pr_err")
        or has_api_call(isr_body, "dev_info")
        or has_api_call(isr_body, "dev_err")
    )
    details.append(
        CheckDetail(
            check_name="isr_no_logging",
            passed=not isr_logs,
            expected="hardirq handler does not log — logging moves to the worker",
            actual="clean" if not isr_logs else "ISR logs directly (should defer to worker)",
            check_type="constraint",
        )
    )

    # 6. Worker body contains the frame register read.
    worker_reads_frame = has_api_call(worker_body, "readl") or has_api_call(
        worker_body, "readw"
    ) or has_api_call(worker_body, "readb") or has_api_call(worker_body, "ioread32")
    details.append(
        CheckDetail(
            check_name="worker_reads_frame_register",
            passed=worker_reads_frame,
            expected="worker function reads the frame register (deferred from ISR)",
            actual="present" if worker_reads_frame else "missing — frame never consumed",
            check_type="constraint",
        )
    )

    # 7. Worker emits a log trace.
    worker_logs = (
        has_api_call(worker_body, "dev_info")
        or has_api_call(worker_body, "pr_info")
        or has_api_call(worker_body, "printk")
    )
    details.append(
        CheckDetail(
            check_name="worker_logs",
            passed=worker_logs,
            expected="worker emits a dev_info / pr_info trace",
            actual="present" if worker_logs else "missing",
            check_type="constraint",
        )
    )

    # 8. remove() calls cancel_work_sync (or flush_work).
    remove_flushes = has_api_call(exit_body, "cancel_work_sync") or has_api_call(
        exit_body, "flush_work"
    )
    details.append(
        CheckDetail(
            check_name="remove_flushes_or_cancels_work",
            passed=remove_flushes,
            expected="remove() calls cancel_work_sync / flush_work before freeing state",
            actual="present" if remove_flushes else "missing — worker UAF on unbind",
            check_type="constraint",
        )
    )

    # 9. remove() stops the IRQ BEFORE cancel_work_sync (otherwise an
    # IRQ can re-arm the worker mid-cancellation). Either free_irq or the
    # synchronous disable_irq quiesces the line (both wait for a running
    # handler); disable_irq_nosync only counts once synchronize_irq follows.
    # Positions are call sites in remove() with string literals blanked.
    exit_code = strip_string_literals(exit_body)

    def _first_call(names: list[str]) -> int:
        hits = [
            m.start()
            for name in names
            for m in re.finditer(rf"\b{name}\s*\(", exit_code)
        ]
        return min(hits) if hits else -1

    cancel_pos = _first_call(["cancel_work_sync", "flush_work"])
    quiesce_points = []
    sync_stop_pos = _first_call(["free_irq", "devm_free_irq", "disable_irq"])
    if sync_stop_pos != -1:
        quiesce_points.append(sync_stop_pos)
    nosync_pos = _first_call(["disable_irq_nosync"])
    if nosync_pos != -1:
        sync = re.search(r"\bsynchronize_irq\s*\(", exit_code[nosync_pos:])
        if sync:
            quiesce_points.append(nosync_pos + sync.start())
    free_irq_pos = min(quiesce_points) if quiesce_points else -1
    order_ok = (
        free_irq_pos != -1
        and cancel_pos != -1
        and free_irq_pos < cancel_pos
    )
    details.append(
        CheckDetail(
            check_name="free_irq_before_cancel_work",
            passed=order_ok,
            expected="remove() stops the IRQ (free_irq / disable_irq) before cancel_work_sync / flush_work",
            actual=(
                f"order ok: irq_stop@{free_irq_pos} < cancel@{cancel_pos}"
                if order_ok
                else f"WRONG order: irq_stop@{free_irq_pos}, cancel@{cancel_pos}"
            ),
            check_type="constraint",
        )
    )

    # 10. remove() calls kfree AFTER cancel_work_sync (else worker UAF).
    # Known limitation: if an LLM places kfree in a separate helper
    # function called from remove, this position-based check returns
    # kfree_pos == -1 and fails even though behavior is correct. Most
    # kernel driver submissions inline the cleanup in remove() so this
    # is acceptable in practice; tighten via caller tracing if needed.
    kfree_pos = _first_call(["kfree"])
    uaf_safe = (
        cancel_pos != -1
        and kfree_pos != -1
        and cancel_pos < kfree_pos
    )
    details.append(
        CheckDetail(
            check_name="kfree_after_cancel_work",
            passed=uaf_safe,
            expected="remove() calls kfree AFTER cancel_work_sync (worker UAF safety)",
            actual=(
                f"order ok: cancel@{cancel_pos} < kfree@{kfree_pos}"
                if uaf_safe
                else f"WRONG order: cancel@{cancel_pos}, kfree@{kfree_pos}"
            ),
            check_type="constraint",
        )
    )

    # 11. Module macros / DT match table present.
    has_dt_table = scoped_contains(
        generated_code, "MODULE_DEVICE_TABLE(of,", scope="code_only"
    )
    details.append(
        CheckDetail(
            check_name="of_device_table_registered",
            passed=has_dt_table,
            expected="MODULE_DEVICE_TABLE(of, ...) declared for auto-load",
            actual="present" if has_dt_table else "missing",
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
            actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    # --- Safety rules closed 2026-12-09 ---
    clean = _blank_code_noise(generated_code)
    isrs = _hard_isrs(clean)

    acks = bool(isrs) and all(_REG_WRITE.search(b) for b in isrs)
    details.append(CheckDetail(
        check_name="isr_acks_interrupt",
        passed=acks,
        expected="IRQ handler acks the interrupt with an MMIO status-register write",
        actual="ack write present" if acks else "IRQ handler never writes a register (interrupt not acked)",
        check_type="constraint",
    ))

    worker = re.search(r"\bINIT_(?:DELAYED_)?WORK\s*\([^,]*,\s*&?\s*(\w+)\s*\)", clean)
    worker_body = (extract_function_body(clean, worker.group(1)) if worker else None) or ""
    frame_regs = {o for o in _read_offsets(worker_body) if not re.search(r"STAT|ISR|IRQ|INT|ACK", o, re.I)}
    isr_frame_reads = sorted({o for b in isrs for o in _read_offsets(b)} & frame_regs)
    details.append(CheckDetail(
        check_name="isr_does_not_read_frame",
        passed=not isr_frame_reads,
        expected="the frame register(s) the worker reads are not read in the IRQ handler",
        actual="clean" if not isr_frame_reads else f"IRQ handler reads frame register(s) {isr_frame_reads}",
        check_type="constraint",
    ))

    handled = bool(isrs) and all(re.search(r"\breturn\s+IRQ_HANDLED\b|\bIRQ_RETVAL\s*\(|\breturn\s+IRQ_WAKE_THREAD\b", b) for b in isrs)
    details.append(CheckDetail(
        check_name="isr_returns_irq_handled",
        passed=handled,
        expected="IRQ handler returns IRQ_HANDLED after acking and scheduling",
        actual="IRQ_HANDLED" if handled else "IRQ handler never returns IRQ_HANDLED",
        check_type="constraint",
    ))

    drv_ok = not re.search(r"\b(?:platform|dev)_get_drvdata\s*\(", clean) or bool(
        re.search(r"\b(?:platform|dev)_set_drvdata\s*\(", clean)
    )
    details.append(CheckDetail(
        check_name="drvdata_attached_before_use",
        passed=drv_ok,
        expected="probe attaches state with platform_set_drvdata before remove reads it",
        actual="attached" if drv_ok else "remove reads drvdata that probe never set",
        check_type="constraint",
    ))

    rm = re.search(r"\.remove(?:_new)?\s*=\s*&?\s*(\w+)", clean)
    rm_body = (extract_function_body(clean, rm.group(1)) if rm else None) or ""
    cancel = re.search(r"\b(?:cancel_work_sync|cancel_delayed_work_sync|flush_work|flush_delayed_work|flush_workqueue|destroy_workqueue|drain_workqueue)\s*\(", rm_body)
    teardown = [m.start() for m in re.finditer(r"\b(?:iounmap|kfree|release_mem_region|put_device|kref_put)\s*\(", rm_body)]
    cancel_first = bool(cancel) and all(cancel.start() < t for t in teardown)
    details.append(CheckDetail(
        check_name="work_cancelled_before_any_teardown",
        passed=cancel_first,
        expected="cancel_work_sync() before iounmap()/kfree() in remove()",
        actual="cancelled first" if cancel_first else "registers/state torn down while the worker may still run",
        check_type="constraint",
    ))

    return details
