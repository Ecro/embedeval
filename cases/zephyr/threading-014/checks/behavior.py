"""Behavioral checks for threading-014.

This TC is L2-skipped (memory ordering cannot be reliably validated at
runtime on native_sim). Behavior file exists for framework symmetry.
"""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    blank_comments,
    function_bodies,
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


_FENCE = re.compile(
    r"\bcompiler_barrier\s*\(|(?<![A-Za-z0-9])_*atomic_thread_fence\s*\(|\b__sync_synchronize\s*\("
    r"|\bbarrier_dsync_fence_full\s*\(|\bbarrier_dmem_fence_full\s*\(|\bbarrier_isync_fence_full\s*\("
    r"|\b__DMB\s*\(|\b__DSB\s*\("
)
_ATOMIC_STORE = (
    r"\b(?:atomic_set|atomic_set_bit|atomic_inc|atomic_add|atomic_or|atomic_cas"
    r"|atomic_store|atomic_store_explicit|atomic_exchange|atomic_exchange_explicit"
    r"|__atomic_store_n|__atomic_store|__atomic_exchange_n|__sync_lock_test_and_set)"
)


def _producer_orders_publish(info: dict, decls: dict[str, str]) -> bool:
    """The data store cannot be moved after the flag store by the compiler.

    Accepted: a fence between the last data store and the flag store; a
    non-relaxed atomic flag store (seq_cst/release orders earlier stores);
    or data and flag both volatile (volatile accesses keep program order).
    """
    body = info["producer_body"]
    flag_pos = min(_writes(body, info["flag"]))
    data_pos = [p for d in info["data"] for p in _writes(body, d) if p < flag_pos]
    if not data_pos:
        return True  # ordering itself is judged by data_before_flag_ordering
    if _FENCE.search(body[max(data_pos):flag_pos]):
        return True
    store = re.match(rf"{_ATOMIC_STORE}\s*\([^;]*;", body[flag_pos:])
    if store and not re.search(_RELAXED, store.group(0)):
        return True
    data_volatile = all(
        re.search(r"\bvolatile\b|" + _ATOMIC_TYPES, decls.get(d, "")) for d in info["data"]
    )
    return data_volatile and bool(re.search(r"\bvolatile\b", info["decl"]))


def _reads_before_wait(code: str, info: dict) -> list[str]:
    """Data the consumer reads before it starts waiting for the flag."""
    clean = strip_string_literals(blank_comments(code))
    body = dict(function_bodies(clean)).get(info["consumer"], "")
    wait = body.find(info["cond"])
    if wait == -1:
        return []
    early = body[:wait]
    return [d for d in info["data"] if re.search(rf"\b{re.escape(d)}\b", early)]



def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Flag write should come AFTER data write in the producer.
    # LLM failure: sets flag first, then writes data. Variable names are taken
    # from the code (the flag the consumer polls, the globals its setter writes).
    info = _flag_analysis(generated_code)
    correct_order = False
    if info and info["data"]:
        body = info["producer_body"]
        first_flag = min(_writes(body, info["flag"]))
        first_data = min(min(_writes(body, d)) for d in info["data"])
        correct_order = first_data < first_flag

    details.append(
        CheckDetail(
            check_name="data_before_flag_ordering",
            passed=correct_order,
            expected="Data write lexically precedes flag-set (with barrier between)",
            actual=(
                "correct order"
                if correct_order
                else (
                    f"'{info['flag']}' set before data {info['data']} in {info['producer']}"
                    if info
                    else "no flag handshake identified"
                )
            ),
            check_type="constraint",
        )
    )

    # Check: the producer's data store is pinned ahead of the flag store
    # (requirement 4, writer side). A barrier in the consumer only does not
    # stop the compiler sinking a plain data store below the flag store.
    if info and info["data"]:
        decls = _globals(strip_string_literals(blank_comments(generated_code)))
        publish_ok = _producer_orders_publish(info, decls)
    else:
        publish_ok = False
    details.append(
        CheckDetail(
            check_name="producer_fence_before_flag",
            passed=publish_ok,
            expected="Fence between data and flag stores, a non-relaxed atomic flag store, "
            "or volatile data and flag",
            actual="ok" if publish_ok else "flag store may be reordered ahead of the data store",
            check_type="constraint",
        )
    )

    # Check: the consumer reads the data only after it has seen the flag
    # (requirement 4, reader side): a value read before the wait is stale.
    early = _reads_before_wait(generated_code, info) if info else []
    details.append(
        CheckDetail(
            check_name="consumer_reads_after_flag",
            passed=bool(info) and not early,
            expected="Consumer reads the shared value only after observing the flag",
            actual="ok" if info and not early else f"read before waiting: {early}",
            check_type="constraint",
        )
    )

    return details
