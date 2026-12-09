"""Behavioral checks for isr-concurrency-012."""

from embedeval.models import CheckDetail
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments, function_bodies, strip_string_literals

import re


def _locked_spans(body: str) -> list[tuple[int, int]]:
    """Regions between a lock and its unlock: k_spin_lock/k_spin_unlock,
    irq_lock/irq_unlock, and K_SPINLOCK(...) { ... } blocks."""
    spans: list[tuple[int, int]] = []
    for lock, unlock in (("k_spin_lock", "k_spin_unlock"), ("irq_lock", "irq_unlock")):
        for m in re.finditer(rf"\b{lock}\s*\(", body):
            u = re.compile(rf"\b{unlock}\s*\(").search(body, m.end())
            spans.append((m.end(), u.start() if u else len(body)))
    for m in re.finditer(r"\bK_SPINLOCK\s*\(", body):
        brace = body.find("{", m.end())
        depth = 0
        for i in range(max(brace, 0), len(body)):
            depth += {"{": 1, "}": -1}.get(body[i], 0)
            if depth == 0:
                spans.append((brace, i))
                break
    return spans


def _irq_context(bodies: dict[str, str], text: str) -> set[str]:
    """irq_offload() targets and the file's helpers they call (2 levels)."""
    seen: set[str] = set()
    frontier = [(n, 2) for n in re.findall(r"\birq_offload\s*\(\s*&?\s*(\w+)", text)]
    while frontier:
        name, budget = frontier.pop()
        if name in seen:
            continue
        seen.add(name)
        if budget > 0 and name in bodies:
            frontier += [(c, budget - 1) for c in re.findall(r"\b(\w+)\s*\(", bodies[name]) if c in bodies]
    return seen


def _shared_names(text: str) -> set[str]:
    """Variables whose ``count`` and ``last_value`` fields the code uses."""
    owners = set(re.findall(r"\b(\w+)\s*(?:\.|->)\s*last_value\b", text))
    return {o for o in owners if re.search(rf"\b{re.escape(o)}\s*(?:\.|->)\s*count\b", text)}


def torn_pair_readers(code: str) -> list[str]:
    """Thread-context functions that take the lock and read both fields, but
    never both inside one critical section (each field in its own section).
    A whole-struct copy (``snap = shared;``) inside a section reads both."""
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))
    in_irq = _irq_context(bodies, text)
    bad: list[str] = []
    for shared in _shared_names(text):
        s = re.escape(shared)
        whole = re.compile(rf"\b{s}\b(?!\s*(?:\.|->))")
        cnt = re.compile(rf"\b{s}\s*(?:\.|->)\s*count\b")
        val = re.compile(rf"\b{s}\s*(?:\.|->)\s*last_value\b")
        for fname, body in bodies.items():
            if fname in in_irq:
                continue
            c_pos = [m.start() for m in cnt.finditer(body)] + [m.start() for m in whole.finditer(body)]
            v_pos = [m.start() for m in val.finditer(body)] + [m.start() for m in whole.finditer(body)]
            if not cnt.search(body) and not whole.search(body):
                continue
            if not val.search(body) and not whole.search(body):
                continue
            spans = _locked_spans(body)
            if not spans:
                continue  # an unlocked reader is judged by the lock checks in static.py
            if not any(
                any(a <= p < b for p in c_pos) and any(a <= p < b for p in v_pos)
                for a, b in spans
            ):
                bad.append(fname)
    return sorted(set(bad))


def updaters_outside_irq(code: str) -> list[str]:
    """Functions that increment ``count`` but do not run in IRQ context via
    irq_offload(), or that thread code calls directly."""
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))
    in_irq = _irq_context(bodies, text)
    bad: list[str] = []
    for shared in _shared_names(text):
        s = re.escape(shared)
        inc = re.compile(
            rf"\b{s}\s*(?:\.|->)\s*count\s*(?:\+\+|\+=)|\+\+\s*{s}\s*(?:\.|->)\s*count\b"
            rf"|\b{s}\s*(?:\.|->)\s*count\s*=(?!=)[^;]*\b{s}\s*(?:\.|->)\s*count\b"
        )
        for fname, body in bodies.items():
            if not inc.search(body):
                continue
            callers = [
                f for f, b in bodies.items()
                if f not in in_irq and re.search(rf"\b{re.escape(fname)}\s*\(", b)
            ]
            if fname not in in_irq or callers:
                bad.append(fname)
    return sorted(set(bad))


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Shared struct declared static (not on stack)
    has_shared_struct = (
        scoped_contains(generated_code, 'static', scope='code_only') and "shared" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="shared_state_static",
            passed=has_shared_struct,
            expected="Shared state in static storage, not on stack",
            actual="present" if has_shared_struct else "missing",
            check_type="constraint",
        )
    )

    has_worker_thread = (
        scoped_contains(generated_code, 'k_thread_create', scope='code_only') or scoped_contains(generated_code, 'K_THREAD_DEFINE', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="worker_thread_defined",
            passed=has_worker_thread,
            expected="Worker thread via k_thread_create or K_THREAD_DEFINE",
            actual="present" if has_worker_thread else "missing",
            check_type="constraint",
        )
    )

    # The reader must observe count and last_value as one pair: both fields
    # read inside the same critical section (spinlock / irq_lock).
    torn = torn_pair_readers(generated_code)
    details.append(
        CheckDetail(
            check_name="pair_read_in_one_critical_section",
            passed=not torn,
            expected="worker reads count and last_value inside a single lock/unlock section",
            actual="consistent pair" if not torn else f"fields read in separate or no sections in {torn}",
            check_type="constraint",
        )
    )

    # The fires happen in IRQ context: the updating handler is run through
    # irq_offload(), never called directly from main()/the thread.
    direct = updaters_outside_irq(generated_code)
    details.append(
        CheckDetail(
            check_name="isr_runs_via_irq_offload",
            passed=not direct,
            expected="the handler that updates count runs only via irq_offload()",
            actual="IRQ context" if not direct else f"called from thread context: {direct}",
            check_type="constraint",
        )
    )

    return details
