"""Static checks for threading-014: memory ordering between threads."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    blank_comments,
    function_bodies,
    scoped_contains,
    strip_string_literals,
)


_ATOMIC_TYPES = r"(?:atomic_t|atomic_val_t|atomic_bool|atomic_int|atomic_uint|atomic_flag|_Atomic\b[^;]*?)"
_RELAXED = r"__ATOMIC_RELAXED|memory_order_relaxed"


def _file_scope(code: str) -> str:
    """``code`` with every function body removed (comments already blanked)."""
    for _name, body in function_bodies(code):
        code = code.replace(body, "")
    return code


def _globals(code: str) -> dict[str, str]:
    """File-scope variable name -> its declaration text."""
    decls: dict[str, str] = {}
    for match in re.finditer(
        r"^[ \t]*([A-Za-z_][^;(){}#=]*?)\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*(?:=[^;]*)?;",
        _file_scope(code),
        re.MULTILINE,
    ):
        if match.group(1).strip():
            decls[match.group(2)] = match.group(0)
    return decls


def _wait_conditions(code: str) -> list[tuple[str, str]]:
    """(function name, condition) of every while/do-while loop and of every
    ``if (...) break;`` (the ``for (;;) { if (flag) break; }`` form)."""
    conds: list[tuple[str, str]] = []
    for name, body in function_bodies(code):
        for match in re.finditer(r"\bwhile\s*\(|\bif\s*\((?=[^;{]*\)\s*\{?\s*break\b)", body):
            depth, i = 1, match.end()
            while i < len(body) and depth:
                depth += {"(": 1, ")": -1}.get(body[i], 0)
                i += 1
            conds.append((name, body[match.end() : i - 1]))
    return conds


def _writes(body: str, var: str) -> list[int]:
    """Offsets in ``body`` where ``var`` is stored (plain or atomic store)."""
    v = re.escape(var)
    pattern = (
        rf"(?<![\w.>])\b{v}\b\s*(?:\[[^\]]*\]\s*)?(?:[-+*/|&^]?=(?!=)|\+\+|--)"
        rf"|\b(?:atomic_set|atomic_set_bit|atomic_inc|atomic_add|atomic_or|atomic_cas"
        rf"|atomic_store|atomic_store_explicit|atomic_exchange|atomic_exchange_explicit"
        rf"|__atomic_store_n|__atomic_store|__atomic_exchange_n|__sync_lock_test_and_set)"
        rf"\s*\(\s*&?\s*{v}\b"
    )
    return [m.start() for m in re.finditer(pattern, body)]


def _flag_analysis(generated_code: str) -> dict:
    """Name-agnostic view of the flag/data handshake.

    flag: a file-scope variable read in a while/do-while condition of one
    function and written by another. data: the other file-scope variables the
    flag writer stores to.
    """
    code = strip_string_literals(blank_comments(generated_code))
    glob = _globals(code)
    bodies = dict(function_bodies(code))
    for consumer, cond in _wait_conditions(code):
        for flag in glob:
            if not re.search(rf"\b{re.escape(flag)}\b", cond):
                continue
            for producer, body in bodies.items():
                if producer == consumer or not _writes(body, flag):
                    continue
                data = [
                    g for g in glob
                    if g != flag and _writes(body, g)
                ]
                return {
                    "flag": flag,
                    "decl": glob[flag],
                    "cond": cond,
                    "consumer": consumer,
                    "producer": producer,
                    "producer_body": body,
                    "data": data,
                }
    return {}


def _atomic_publish(info: dict) -> bool:
    """Flag stored and polled through non-relaxed atomics (seq_cst/acq-rel)."""
    if not info:
        return False
    flag = re.escape(info["flag"])
    body = info["producer_body"]
    store = re.search(
        rf"\b(?:atomic_set|atomic_set_bit|atomic_inc|atomic_add|atomic_or|atomic_cas"
        rf"|atomic_store|atomic_store_explicit|atomic_exchange|atomic_exchange_explicit"
        rf"|__atomic_store_n|__atomic_store|__atomic_exchange_n)\s*\(\s*&?\s*{flag}\b[^;]*;",
        body,
    )
    load = re.search(
        rf"\b(?:atomic_get|atomic_test_bit|atomic_load|atomic_load_explicit|__atomic_load_n"
        rf"|__atomic_load)\s*\(\s*&?\s*{flag}\b[^)]*\)",
        info["cond"],
    )
    if not store or not load:
        return False
    return not re.search(_RELAXED, store.group(0)) and not re.search(_RELAXED, load.group(0))



def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    has_kernel_h = scoped_contains(generated_code, 'zephyr/kernel.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="kernel_header",
            passed=has_kernel_h,
            expected="zephyr/kernel.h included",
            actual="present" if has_kernel_h else "missing",
            check_type="exact_match",
        )
    )

    has_two_threads = (
        generated_code.count("K_THREAD_DEFINE") >= 2
        or generated_code.count("k_thread_create") >= 2
    )
    details.append(
        CheckDetail(
            check_name="two_threads_defined",
            passed=has_two_threads,
            expected="Two threads (producer and consumer) created",
            actual="present" if has_two_threads else "missing (<2 threads)",
            check_type="constraint",
        )
    )

    info = _flag_analysis(generated_code)
    clean = strip_string_literals(blank_comments(generated_code))

    # A fence call, or a flag published and polled through non-relaxed
    # (seq_cst) atomics such as Zephyr's atomic_set()/atomic_get(), which
    # order the data store before the flag store by themselves.
    has_fence = bool(
        re.search(
            r"\bcompiler_barrier\s*\(|"
            r"(?<![A-Za-z0-9])_*atomic_thread_fence\s*\(|"
            r"\b__sync_synchronize\s*\(|"
            r"\bbarrier_dsync_fence_full\s*\(|"
            r"\bbarrier_dmem_fence_full\s*\(",
            clean,
        )
    )
    has_barrier = has_fence or _atomic_publish(info)
    details.append(
        CheckDetail(
            check_name="explicit_memory_barrier",
            passed=has_barrier,
            expected="compiler_barrier()/fence between data+flag, or seq_cst atomic flag store/load",
            actual="present"
            if has_barrier
            else "missing — compiler may reorder data and flag writes",
            check_type="constraint",
        )
    )

    flag_is_volatile = bool(info) and bool(
        re.search(r"\bvolatile\b", info["decl"])
        or re.search(_ATOMIC_TYPES, info["decl"])
        or re.search(
            rf"\b(?:atomic_get|atomic_test_bit|atomic_load|atomic_load_explicit"
            rf"|__atomic_load_n|__atomic_load)\s*\(\s*&?\s*{re.escape(info['flag'])}\b",
            info["cond"],
        )
    )
    details.append(
        CheckDetail(
            check_name="shared_flag_volatile",
            passed=flag_is_volatile,
            expected="Shared flag volatile or atomic so the compiler reloads it on each read",
            actual=(
                f"flag '{info['flag']}' reloaded each read"
                if flag_is_volatile
                else (
                    f"flag '{info['flag']}' is a plain variable — compiler may hoist the read"
                    if info
                    else "no flag handshake identified"
                )
            ),
            check_type="constraint",
        )
    )

    has_wait_loop = bool(info)
    details.append(
        CheckDetail(
            check_name="consumer_waits_for_flag",
            passed=has_wait_loop,
            expected="Consumer waits (while/poll) for a flag another thread sets",
            actual=(
                f"{info['consumer']} polls '{info['flag']}' set by {info['producer']}"
                if info
                else "missing"
            ),
            check_type="constraint",
        )
    )

    return details
