"""Behavioral checks for ISR-safe ring buffer implementation."""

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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate ring buffer behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Put/get/full/empty/FIFO behaviour is graded at L2 by the hidden Ztest
    # suite (checks/ztest/), through the rb_init/rb_put/rb_get interface the
    # prompt names. The keyword proxies that stood here could not tell a
    # working ring buffer from one that names its fields head and tail.

    # Check 6b: lock-free publication order. rb_put must store the byte
    # before the atomic head update that makes it visible, and rb_get must
    # copy the byte out before the atomic tail update that frees the slot;
    # the other order lets the other side see an unwritten or reused slot.
    # (Not observable in the hidden suite: the ISR runs to completion.)
    clean = strip_string_literals(blank_comments(generated_code))
    order_problems = []
    for func, store, what in (
        ("rb_put", True, "byte stored before head is published"),
        ("rb_get", False, "byte read before tail is released"),
    ):
        body = extract_function_body(clean, func)
        if body is not None and not slot_access_before_publish(body, store):
            order_problems.append(f"{func}: not {what}")
    details.append(
        CheckDetail(
            check_name="slot_access_before_index_publish",
            passed=not order_problems,
            expected="rb_put stores the byte before advancing head; rb_get reads it before advancing tail",
            actual="correct order" if not order_problems else "; ".join(order_problems),
            check_type="constraint",
        )
    )

    # Check 7: Atomic operations used for indices
    # Zephyr atomic_t, C11 stdatomic or GCC __atomic_/__sync_ builtins: the
    # prompt asks for "atomic operations", not for one API.
    has_atomic_indices = (
        re.search(
            r"\batomic_t\b|\b_Atomic\b|\batomic_(?:u?int\w*|size_t|bool)\b"
            r"|\b(?:atomic_\w+|__atomic_\w+|__sync_\w+)\s*\(",
            clean,
        )
        is not None
    )
    details.append(
        CheckDetail(
            check_name="atomic_index_operations",
            passed=has_atomic_indices,
            expected="Atomic operations for index management",
            actual="atomic operations found" if has_atomic_indices else "no atomic ops",
            check_type="exact_match",
        )
    )

    # Check 8: No mutex/semaphore usage (lock-free constraint)
    mutex_patterns = ["k_mutex", "k_sem", "pthread_mutex", "k_spin_lock"]
    has_mutex = any(p in stripped for p in mutex_patterns)
    details.append(
        CheckDetail(
            check_name="no_mutex_semaphore",
            passed=not has_mutex,
            expected="No mutex/semaphore usage (lock-free)",
            actual="mutex/semaphore found" if has_mutex else "lock-free confirmed",
            check_type="constraint",
        )
    )

    # Check 9: No forbidden APIs inside ISR bodies
    # LLM failure: calling printk, k_malloc, k_mutex_lock, k_sleep in ISR
    isr_violations = check_no_isr_forbidden(generated_code)
    details.append(
        CheckDetail(
            check_name="no_forbidden_apis_in_isr",
            passed=len(isr_violations) == 0,
            expected="No printk/k_malloc/k_mutex_lock/k_sleep inside ISR bodies",
            actual="clean" if not isr_violations else f"violations: {isr_violations}",
            check_type="constraint",
        )
    )

    # Check 10: No cross-platform API contamination (FreeRTOS, Arduino, POSIX)
    # LLM failure: mixing in xQueueSend, pthread_mutex_lock, etc.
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

    # Check: no dynamic allocation in callback/handler functions
    callback_patterns = [r"void\s+\w*(?:callback|handler|cb|isr|irq)\w*\s*\("]
    malloc_in_callback = False
    for pat in callback_patterns:
        for match in re.finditer(pat, stripped, re.IGNORECASE):
            # Find the function body
            rest = stripped[match.start() :]
            brace = rest.find("{")
            if brace == -1:
                continue
            start = match.start() + brace + 1
            depth = 1
            for i in range(start, len(stripped)):
                if stripped[i] == "{":
                    depth += 1
                elif stripped[i] == "}":
                    depth -= 1
                if depth == 0:
                    body = stripped[start:i]
                    if "k_malloc" in body or "malloc" in body:
                        malloc_in_callback = True
                    break
    details.append(
        CheckDetail(
            check_name="no_malloc_in_callbacks",
            passed=not malloc_in_callback,
            expected="No k_malloc/malloc in callback/handler functions",
            actual="clean"
            if not malloc_in_callback
            else "malloc found in callback — forbidden in ISR/callback context",
            check_type="constraint",
        )
    )

    return details
