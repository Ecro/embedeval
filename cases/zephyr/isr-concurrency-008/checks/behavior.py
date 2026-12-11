"""Behavioral checks for lock-free SPSC ring queue."""

import re

from embedeval.check_utils import (
    blank_comments,
    check_no_cross_platform_apis,
    check_no_isr_forbidden,
    extract_function_body,
    strip_comments,
    strip_string_literals,
)
from embedeval.models import CheckDetail

# Atomic writes that move a ring index (Zephyr, C11 and GCC builtins).
_ATOMIC_WRITE = re.compile(
    r"\b(?:atomic_(?:set|inc|dec|add|sub|cas|or|and|xor|clear|ptr_set|ptr_cas)"
    r"|atomic_store(?:_explicit)?|atomic_fetch_\w+|atomic_compare_exchange_\w+"
    r"|__atomic_\w+|__sync_\w+)\s*\("
)
# A store into a buffer slot: ``buf[i] = x``, ``buf[i].field = x``, memcpy.
_SLOT_STORE = re.compile(r"\]\s*(?:\.\s*\w+\s*)*=(?!=)|\bmemcpy\s*\(|\bmemmove\s*\(")
# A load from a buffer slot: ``x = buf[i]`` / ``x = buf[i].field``, memcpy.
_SLOT_LOAD = re.compile(
    r"(?<![=!<>])=(?!=)\s*(?:\(\s*\w+\s*\)\s*)?[\w.>\-]+\s*\[|\bmemcpy\s*\(|\bmemmove\s*\("
)


def _first_slot_access(body: str, store: bool) -> int:
    """Offset of the first store into (``store``) or load from a buffer slot,
    including through a pointer taken to a slot (``e = &buf[i]; e->x = ..``);
    -1 when there is none."""
    patterns = [_SLOT_STORE if store else _SLOT_LOAD]
    for ptr in set(re.findall(r"\b(\w+)\s*=\s*&\s*[\w.>\-]+\s*\[", body)):
        p = re.escape(ptr)
        if store:
            # ``*p = x`` as a statement, not the ``T *p = &buf[i]`` declaration
            patterns.append(
                re.compile(
                    rf"\b{p}\s*->\s*\w+\s*=(?!=)|(?:^|[;{{}}])\s*\*\s*{p}\s*=(?!=)",
                    re.M,
                )
            )
        else:
            patterns.append(re.compile(rf"\b{p}\s*->|(?:[=(,]|\breturn)\s*\*\s*{p}\b"))
    hits = [m.start() for pat in patterns for m in [pat.search(body)] if m]
    return min(hits) if hits else -1


def slot_access_before_publish(body: str, store: bool) -> bool:
    """True unless ``body`` touches a buffer slot only after its last atomic
    index write -- the write that publishes the slot (producer, ``store``) or
    hands it back (consumer). Bodies with no slot access or no atomic write
    are not judged."""
    writes = [m.start() for m in _ATOMIC_WRITE.finditer(body)]
    first = _first_slot_access(body, store)
    if not writes or first == -1:
        return True
    return first < writes[-1]


# Zephyr's portable fence API (zephyr/sys/barrier.h) and the GCC builtin
_ZEPHYR_FENCES = (
    "barrier_dmem_fence_full",
    "barrier_dsync_fence_full",
    "__sync_synchronize",
)

# A barrier call: compiler fences, CMSIS/ARM intrinsics, C11/GCC fences and
# Zephyr's portable fence API.
_BARRIER_CALL = re.compile(
    r"\b(?:compiler_barrier|COMPILER_BARRIER|barrier|__dmb|__DMB|__DSB|__ISB"
    r"|(?:__)?atomic_thread_fence|barrier_dmem_fence_full|barrier_dsync_fence_full"
    r"|__sync_synchronize)\s*\("
)
# The atomic write that advances (publishes) an index.
_INDEX_ADVANCE = re.compile(r"\batomic_(?:set|inc|add|cas)\s*\(")
# Index writes that order every earlier access by themselves: Zephyr's
# atomic_* API ("all Zephyr atomic APIs are expected to include a full memory
# barrier", doc/kernel/services/other/atomic.rst; atomic_set is a SEQ_CST
# exchange), __sync_* builtins, and C11/GCC atomics that are not given a
# weaker order than release.
_ZEPHYR_ATOMIC = re.compile(
    r"\batomic_(?:set|inc|dec|add|sub|cas|or|and|xor|clear|ptr_set|ptr_cas)\s*\("
)
_STRONG_ORDER = re.compile(
    r"\b(?:memory_order_(?:release|acq_rel|seq_cst)"
    r"|__ATOMIC_(?:RELEASE|ACQ_REL|SEQ_CST))\b"
)


def _publish_orders_prior_accesses(body: str, start: int) -> bool:
    """The first atomic index write in ``body`` at or after ``start`` is itself
    a release (or stronger) operation, so no separate barrier is needed."""
    m = _ATOMIC_WRITE.search(body, start)
    if not m:
        return False
    if _ZEPHYR_ATOMIC.match(body, m.start()) or body.startswith("__sync_", m.start()):
        return True
    depth, end = 0, len(body)
    for i in range(m.end() - 1, len(body)):
        depth += {"(": 1, ")": -1}.get(body[i], 0)
        if depth == 0:
            end = i
            break
    call = body[m.start(): end]
    if "_explicit" in call.split("(", 1)[0] or call.startswith("__atomic_"):
        return bool(_STRONG_ORDER.search(call))
    return True  # C11 atomic_store()/atomic_fetch_*(): seq_cst


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate SPSC queue behavioral correctness."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: spsc_queue struct (or equivalent) defined
    has_struct = bool(
        re.search(
            r"struct\s+\w*(?:spsc|queue|ring|fifo)\w*\s*\{",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="queue_struct_defined",
            passed=has_struct,
            expected="SPSC queue struct defined",
            actual="struct found" if has_struct else "no queue struct",
            check_type="exact_match",
        )
    )

    # Check 2: Push (producer) function defined
    has_push = bool(
        re.search(
            r"\b\w*(?:push|put|enq|write|produce)\w*\s*\(",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="push_function_defined",
            passed=has_push,
            expected="Producer push/put function defined",
            actual="push function found" if has_push else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: Pop (consumer) function defined
    has_pop = bool(
        re.search(
            r"\b\w*(?:pop|get|deq|read|consume)\w*\s*\(", generated_code, re.IGNORECASE
        )
    )
    details.append(
        CheckDetail(
            check_name="pop_function_defined",
            passed=has_pop,
            expected="Consumer pop/get function defined",
            actual="pop function found" if has_pop else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Full condition checked (prevent overflow)
    # LLM failure: no full check — producer overwrites unconsumed data
    has_full_check = bool(
        re.search(
            r"(return\s+-\d+|full|== \w*SIZE|== \w*DEPTH)",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="full_condition_checked",
            passed=has_full_check,
            expected="Full condition checked in push (overflow guard)",
            actual="full check found" if has_full_check else "no overflow guard",
            check_type="constraint",
        )
    )

    # Check 5: Empty condition checked (prevent underflow)
    has_empty_check = bool(
        re.search(
            r"(return\s+-\d+|empty|== \w*SIZE|read.*==.*write|write.*==.*read)",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="empty_condition_checked",
            passed=has_empty_check,
            expected="Empty condition checked in pop (underflow guard)",
            actual="empty check found" if has_empty_check else "no underflow guard",
            check_type="constraint",
        )
    )

    # Check 6: Memory barrier present (compiler_barrier, __dmb, atomic_thread_fence)
    barrier_patterns = [
        "compiler_barrier",
        "__dmb",
        "atomic_thread_fence",
        "__DSB",
        "__ISB",
        "barrier()",
        "COMPILER_BARRIER",
        *_ZEPHYR_FENCES,
    ]
    has_barrier = any(b in generated_code for b in barrier_patterns)
    # Without an explicit fence, both index advances (after the slot store in
    # push, after the slot load in pop) must be ordering atomics themselves.
    order_clean = strip_string_literals(blank_comments(generated_code))
    self_ordered = []
    for func, store in (("spsc_push", True), ("spsc_pop", False)):
        body = extract_function_body(order_clean, func)
        access = _first_slot_access(body, store) if body is not None else -1
        self_ordered.append(
            access != -1 and _publish_orders_prior_accesses(body, access)
        )
    ordering_ok = has_barrier or all(self_ordered)
    details.append(
        CheckDetail(
            check_name="memory_barrier_present",
            passed=ordering_ok,
            expected=(
                "Memory ordering before advancing index: a barrier, or index "
                "advances that are full-barrier atomics (Zephyr atomic_set)"
            ),
            actual=(
                "barrier found"
                if has_barrier
                else "index advances are ordering atomics"
                if ordering_ok
                else "no memory barrier"
            ),
            check_type="constraint",
        )
    )

    # Check 7: No forbidden APIs inside ISR bodies (if ISR bodies present)
    # LLM failure: calling k_malloc or printk inside an ISR that pushes to the queue
    isr_violations = check_no_isr_forbidden(generated_code)
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=len(isr_violations) == 0,
            expected="No printk/k_malloc/k_sleep inside ISR bodies (if any)",
            actual="clean" if not isr_violations else f"violations: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 8: No cross-platform API contamination
    # LLM failure: using xQueueSend (FreeRTOS) or pthread_mutex (POSIX)
    cross_platform = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_platform) == 0,
            expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
            actual="clean"
            if not cross_platform
            else f"found: {[a for a, _ in cross_platform]}",
            check_type="constraint",
        )
    )

    # Check 9: Memory barrier appears BETWEEN data write and index advance
    # LLM failure: placing barrier before data write or after atomic_set — both are useless.
    # Any barrier in that window counts, even when another (e.g. an acquire
    # fence before the full check) comes earlier in the function.
    clean_code = strip_string_literals(blank_comments(generated_code))
    push_body = extract_function_body(clean_code, "spsc_push")
    if push_body is None:
        push_fn_match = re.search(
            r"\b(\w*(?:push|enq|produce|put|write)\w*)\s*\([^)]*\)\s*\{",
            clean_code,
            re.IGNORECASE,
        )
        if push_fn_match:
            push_body = extract_function_body(clean_code, push_fn_match.group(1))
    if push_body is not None:
        data_write_pos = _first_slot_access(push_body, True)
        publish = (
            _INDEX_ADVANCE.search(push_body, data_write_pos)
            if data_write_pos != -1
            else None
        )
        atomic_pos = publish.start() if publish else -1
        fenced = bool(
            publish and _BARRIER_CALL.search(push_body[data_write_pos:atomic_pos])
        )
        self_ordering = data_write_pos != -1 and _publish_orders_prior_accesses(
            push_body, data_write_pos
        )
        barrier_ordered = fenced or self_ordering
        if fenced:
            actual_barrier_msg = "correct: data_write < barrier < index advance"
        elif self_ordering:
            actual_barrier_msg = "correct: index advance is a full-barrier atomic"
        elif data_write_pos == -1 or atomic_pos == -1:
            actual_barrier_msg = (
                f"could not locate data write / index advance: "
                f"data_write={data_write_pos}, index_advance={atomic_pos}"
            )
        else:
            actual_barrier_msg = (
                "no barrier between the data write and the index advance"
            )
    else:
        barrier_ordered = False
        actual_barrier_msg = "push/enqueue function not found"
    details.append(
        CheckDetail(
            check_name="barrier_between_data_and_index_update",
            passed=barrier_ordered,
            expected=(
                "Data write (buf[...]=) ordered before the index advance: a barrier "
                "between them, or an advance that is itself a full-barrier atomic"
            ),
            actual=actual_barrier_msg,
            check_type="constraint",
        )
    )

    # Check 10: data access ordered before the index update, on both sides.
    # spsc_push must store the byte before advancing write_idx; spsc_pop must
    # copy the byte out before advancing read_idx, or the producer may reuse
    # the slot under it.
    clean = strip_string_literals(blank_comments(generated_code))
    order_problems = []
    for func, store, what in (
        ("spsc_push", True, "byte stored before write_idx advances"),
        ("spsc_pop", False, "byte read before read_idx advances"),
    ):
        body = extract_function_body(clean, func)
        if body is not None and not slot_access_before_publish(body, store):
            order_problems.append(f"{func}: not {what}")
    details.append(
        CheckDetail(
            check_name="slot_access_before_index_advance",
            passed=not order_problems,
            expected="push writes buf[] before atomic_set(write_idx); pop reads buf[] before atomic_set(read_idx)",
            actual="correct order" if not order_problems else "; ".join(order_problems),
            check_type="constraint",
        )
    )

    return details
