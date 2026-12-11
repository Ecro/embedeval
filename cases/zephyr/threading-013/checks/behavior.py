"""Behavioral checks for shared memory IPC implementation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
    strip_comments,
    strip_string_literals,
)
from embedeval.models import CheckDetail

_LHS = r"\w+(?:\s*(?:\.|->)\s*\w+|\s*\[[^\]]*\])*"
# `x.y = v;` (not ==, <=, >=, !=)
_ASSIGN = re.compile(rf"(?<![=!<>])\b(?P<lhs>{_LHS})\s*=(?!=)\s*(?P<rhs>[^;]+);")
# store through a call: atomic_set(&s->state, V), __atomic_store_n(&x, V, ...),
# or a model's own wrapper such as shm_flag_store_release(&shm.state, V)
_CALL_STORE = re.compile(
    rf"\b\w+\s*\(\s*&\s*(?P<lhs>{_LHS})\s*,\s*(?P<rhs>[^,();]+(?:\([^()]*\))?)\s*[,)]"
)


_WRAPPER = re.compile(
    r"^[ \t]*(?:static\s+)?(?:inline\s+|__always_inline\s+|ALWAYS_INLINE\s+)*"
    r"[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^()]*)\)\s*\{\s*(?:return\s+)?([^;{}]+);\s*\}",
    re.MULTILINE,
)


def _inline_wrappers(code: str) -> str:
    """Inline one-statement wrappers around a shared access at their call sites.

    ``static inline void flag_release(uint32_t v) { __atomic_store_n(&shm.flag,
    v, __ATOMIC_RELEASE); }`` called as ``flag_release(SHM_FLAG_FULL)`` becomes
    ``__atomic_store_n(&shm.flag, SHM_FLAG_FULL, __ATOMIC_RELEASE)`` there
    (parenthesised when the call sits inside an expression), so the store and
    its constant value are seen where the handshake happens.
    Only wrappers whose body touches a struct member are inlined.
    """
    wrappers = {}
    for m in _WRAPPER.finditer(code):
        name, params, body = m.group(1), m.group(2), m.group(3)
        if name in ("main", "if", "while", "for", "switch") or not re.search(r"\.|->", body):
            continue
        names = [] if params.strip() in ("", "void") else [
            (re.findall(r"\w+", p) or [""])[-1] for p in params.split(",")
        ]
        wrappers[name] = (names, body.strip(), m.start(), m.end())
    if not wrappers:
        return code

    def args_of(text: str, open_paren: int) -> tuple[list[str], int]:
        depth, cur, args = 0, "", []
        for i in range(open_paren, len(text)):
            ch = text[i]
            if ch == "(":
                depth += 1
                if depth == 1:
                    continue
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    return [a for a in args if a], i
            if ch == "," and depth == 1:
                args.append(cur.strip())
                cur = ""
            else:
                cur += ch
        return [], -1

    defs = sorted((v[2], v[3]) for v in wrappers.values())
    call = re.compile(r"\b(" + "|".join(map(re.escape, wrappers)) + r")\s*\(")
    out, pos = [], 0
    for m in call.finditer(code):
        if m.start() < pos or any(s <= m.start() < e for s, e in defs):
            continue
        names, body, _s, _e = wrappers[m.group(1)]
        args, close = args_of(code, m.end() - 1)
        if close == -1 or len(args) != len(names):
            continue
        for n, a in zip(names, args):
            a = a if re.fullmatch(r"[\w.]+", a) else f"({a})"
            body = re.sub(rf"\b{re.escape(n)}\b", lambda _m, a=a: a, body)
        statement = re.search(r"(?:^|[;{}])\s*$", code[: m.start()]) and re.match(
            r"\s*;", code[close + 1 :]
        )
        out.append(code[pos : m.start()] + (body if statement else f"({body})"))
        pos = close + 1
    out.append(code[pos:])
    return "".join(out)


_BARRIER_CALL = re.compile(
    r"\b(?:barrier_\w+|compiler_barrier|__DSB|__DMB|__ISB|__COMPILER_BARRIER|k_smp_mb"
    r"|__sync_\w+|__atomic_thread_fence|__atomic_signal_fence|atomic_thread_fence"
    r"|atomic_signal_fence|atomic_set|atomic_store|atomic_exchange|__dmb|__dsb)\s*\("
    r"|\b(?:__asm__|asm)\s*(?:__volatile__|volatile)\s*\("
    r"|\b__ATOMIC_(?:RELEASE|ACQ_REL|SEQ_CST)\b"
    r"|\bmemory_order_(?:release|acq_rel|seq_cst)\b"
)


def _parts(lhs: str) -> tuple[str, str]:
    names = re.findall(r"\w+", re.sub(r"\[[^\]]*\]", "", lhs))
    return names[0], names[-1]


def _stores(code: str) -> list[tuple[str, str, str, str, int]]:
    """(function, root, field, value, offset) for every store in a function."""
    out = []
    for func, body in function_bodies(code):
        for pattern in (_ASSIGN, _CALL_STORE):
            for m in pattern.finditer(body):
                root, field = _parts(m.group("lhs"))
                out.append((func, root, field, " ".join(m.group("rhs").split()), m.start()))
    return out


def _conditions(code: str) -> list[str]:
    """while/if conditions (``->`` read as ``.``), plus each one again with a
    tested local copy replaced by what it was loaded from:
    ``claimed = __atomic_compare_exchange_n(&shm.state, &exp, WRITING, ...);
    if (!claimed)`` and ``ready = shm->ready_flag; if (ready != shm->ack)``."""
    conditions = [
        m.group(1).replace("->", ".")
        for m in re.finditer(r"\b(?:while|if)\s*\(([^;{]*)\)\s*[{\w]", code)
    ]
    copies: dict[str, list[str]] = {}
    for m in re.finditer(r"\b(\w+)\s*=(?!=)\s*([^;]*);", code):
        if re.search(r"(?:\.|->)\s*\w+", m.group(2)):
            copies.setdefault(m.group(1), []).append(m.group(2).replace("->", "."))
    expanded = []
    for cond in conditions:
        for name, rhss in copies.items():
            if re.search(rf"\b{re.escape(name)}\b", cond):
                expanded += [
                    re.sub(rf"\b{re.escape(name)}\b", lambda _m, r=r: f"({r})", cond)
                    for r in rhss
                ]
    return conditions + expanded


def _counter_pairs(code: str) -> set[tuple[str, str]]:
    """Counter handshakes (ready/ack, head/tail): two shared fields, each
    stored outside main, tested for (in)equality against each other."""
    stored = {field for func, _r, field, _v, _p in _stores(code) if func != "main"}
    side = r"\(?\s*(?:\w+\s*\.\s*)+(\w+)\s*\)?"
    pairs = set()
    for cond in _conditions(code):
        for m in re.finditer(rf"{side}\s*(?:==|!=)\s*{side}", cond):
            a, b = m.group(1), m.group(2)
            if a != b and a in stored and b in stored:
                pairs.add((a, b))
    return pairs


def _handshake_fields(code: str) -> set[str]:
    """Fields stored with 2+ distinct values and tested in a while/if condition,
    plus counter pairs (see ``_counter_pairs``).

    Names and values are the model's own. The checks used to demand a field
    called flag/ready/valid set to 1/true and cleared to 0/false, which failed
    enum state machines (SHM_EMPTY/SHM_WRITING/SHM_READY) and atomic_set().
    """
    # A state flag takes constant values (0/1, true/false, SHM_READY, ...)
    # and is tested for equality; a counter takes computed values and is
    # range-compared. Without both filters loop counters qualified.
    constant = re.compile(r"-?\d+[uU]?|true|false|[A-Z][A-Z0-9_]*")
    values: dict[str, set[str]] = {}
    for _func, _root, field, value, _pos in _stores(code):
        if constant.fullmatch(value):
            values.setdefault(field, set()).add(value)
    conditions = _conditions(code)
    fields = {
        field
        for field, vals in values.items()
        if len(vals) >= 2
        and any(
            re.search(rf"\b{field}\b", cond) and not re.search(r"[<>]", cond)
            for cond in conditions
        )
    }
    for a, b in _counter_pairs(code):
        fields |= {a, b}
    return fields


def _flag_tests(body: str, handshake: set[str]) -> list[int]:
    """Offsets of while/if conditions in ``body`` that read a handshake field.

    A local copy counts too: ``st = __atomic_load_n(&shm.ctrl.state, ...);
    if (st == SLOT_FREE)`` tests the flag through ``st``.
    """
    found = []
    names = set(handshake)
    for m in re.finditer(r"\b(\w+)\s*=(?!=)\s*([^;]*);", body):
        if any(re.search(rf"\b{re.escape(f)}\b", m.group(2)) for f in handshake):
            names.add(m.group(1))
    handshake = names
    for m in re.finditer(r"\b(?:while|if)\s*\(", body):
        depth, i = 1, m.end()
        while i < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[i], 0)
            i += 1
        cond = body[m.end() : i - 1]
        if any(re.search(rf"\b{re.escape(f)}\b", cond) for f in handshake):
            found.append(m.start())
    return found


def _shared_accesses(
    body: str, roots: set[str], handshake: set[str], payload: set[str] | None = None
) -> list[tuple[int, bool]]:
    """(offset, is_store) of every access to a non-handshake field of the shared region.

    With ``payload`` given, only accesses that reach one of those fields count.
    """
    out = []
    for root in roots:
        pat = re.compile(rf"(?<![\w.>])\b{re.escape(root)}\s*((?:(?:\.|->)\s*\w+|\[[^\]]*\])+)")
        for m in pat.finditer(body):
            fields = re.findall(r"\w+", re.sub(r"\[[^\]]*\]", "", m.group(1)))
            if not fields or any(f in handshake for f in fields):
                continue
            if payload and not any(f in payload for f in fields):
                continue
            after = body[m.end():]
            is_store = bool(re.match(r"\s*(?:[-+*/|&^]?=(?!=)|\+\+|--)", after)) or bool(
                re.search(r"\b(?:memcpy|memset|memmove)\s*\(\s*\(?[^,]*$", body[max(0, m.start() - 40): m.start()])
                and re.match(r"[^,]*,", after)
            )
            out.append((m.start(), is_store))
    return sorted(out)


def _payload_fields(
    stores: list[tuple[str, str, str, str, int]],
    handshake: set[str],
    bodies: dict[str, str],
) -> set[str]:
    """Fields published by the handshake: stored, in a function that stores a
    handshake field, before its last such store (directly or in a helper it
    calls there). A ``magic`` written after the flag in an init function, or a
    ``dropped`` counter bumped when the slot is busy, is not the payload.
    Empty when nothing qualifies; callers then treat every field as payload.
    """
    payload: set[str] = set()
    by_func: dict[str, list[tuple[str, int]]] = {}
    for func, _root, field, _value, pos in stores:
        by_func.setdefault(func, []).append((field, pos))
    for func, items in by_func.items():
        flag_pos = [pos for field, pos in items if field in handshake]
        if not flag_pos or func == "main":
            continue
        last = max(flag_pos)
        payload |= {
            field for field, pos in items if field not in handshake and pos < last
        }
        for m in re.finditer(r"\b(\w+)\s*\(", bodies.get(func, "")[:last]):
            called = by_func.get(m.group(1), [])
            payload |= {f for f, _p in called if f not in handshake}
    return payload


def _seqlock_writer(
    func: str,
    body: str,
    stores: list[tuple[str, str, str, str, int]],
    roots: set[str],
    handshake: set[str],
    payload: set[str],
    bodies: dict[str, str],
) -> bool:
    """``func`` writes the payload under a sequence counter a reader re-checks.

    A writer need not wait for a free slot when it brackets its payload writes
    with two stores to a counter field (odd before, even after) and some other
    function reads that counter on both sides of its payload read, retrying on
    a change — the reader then never keeps a torn copy.
    """
    own = [(field, pos) for f2, _r, field, _v, pos in stores if f2 == func]
    for counter in {field for field, _pos in own} - handshake:
        marks = sorted(pos for field, pos in own if field == counter)
        rest = (payload - {counter}) or None
        skip = handshake | {counter}
        writes = [p for p, st in _shared_accesses(body, roots, skip, rest) if st]
        if len(marks) < 2 or not writes:
            continue
        if not marks[0] < min(writes) <= max(writes) < marks[-1]:
            continue
        for other, other_body in bodies.items():
            if other == func:
                continue
            seq_reads = [
                m.start()
                for root in roots
                for m in re.finditer(
                    rf"(?<![\w.>])\b{re.escape(root)}\s*(?:(?:\.|->)\s*\w+\s*)*"
                    rf"(?:\.|->)\s*{re.escape(counter)}\b",
                    other_body,
                )
            ]
            reads = _shared_accesses(other_body, roots, skip, rest)
            data_reads = [p for p, st in reads if not st]
            if len(seq_reads) >= 2 and any(
                min(seq_reads) < p < max(seq_reads) for p in data_reads
            ):
                return True
    return False


def _handshake_order(code: str) -> dict[str, list[str]]:
    """Problems with when each side touches the payload relative to the flag.

    producer: tests the flag before writing the payload (waits for the slot)
    consumer: tests the flag before reading the payload, and hands the slot
              back (its last flag store) only after its last payload read
    Helpers whose only flag test is in their caller are accepted.
    """
    clean = strip_string_literals(strip_comments(code))
    handshake = _handshake_fields(clean)
    if not handshake:
        return {}
    stores = _stores(clean)
    roots = {root for _f, root, field, _v, _p in stores if field in handshake}
    bodies = dict(function_bodies(clean))
    payload = _payload_fields(stores, handshake, bodies) - _rmw_counters(clean)
    payload = payload or None
    problems: dict[str, list[str]] = {"producer": [], "consumer": [], "release": []}

    def caller_tests_first(func: str) -> bool:
        callers = [
            (name, m.start())
            for name, body in bodies.items()
            for m in re.finditer(rf"\b{re.escape(func)}\s*\(", body)
            if name != func
        ]
        return bool(callers) and all(
            any(t < pos for t in _flag_tests(bodies[name], handshake)) for name, pos in callers
        )

    def init_before_threads(func: str) -> bool:
        """Every call of ``func`` is in main, before main starts a thread,
        and no statically defined thread starts on its own."""
        main = bodies.get("main")
        if main is None or re.search(
            r"\bK_THREAD_DEFINE\s*\((?:[^()]|\([^()]*\))*,\s*(?:0|K_NO_WAIT)\s*\)",
            clean,
        ):
            return False
        if any(
            re.search(rf"\b{re.escape(func)}\s*\(", b)
            for n, b in bodies.items()
            if n not in ("main", func)
        ):
            return False
        calls = [m.start() for m in re.finditer(rf"\b{re.escape(func)}\s*\(", main)]
        start = re.search(r"\bk_thread_(?:create|start|resume)\s*\(", main)
        return bool(calls) and start is not None and max(calls) < start.start()

    for func, body in bodies.items():
        if func == "main" or init_before_threads(func):
            continue
        accesses = _shared_accesses(body, roots, handshake, payload)
        writes = [pos for pos, st in accesses if st]
        reads = [pos for pos, st in accesses if not st]
        tests = _flag_tests(body, handshake)
        if writes:
            if (
                not any(t < writes[0] for t in tests)
                and not caller_tests_first(func)
                and not _seqlock_writer(
                    func, body, stores, roots, handshake, payload or set(), bodies
                )
            ):
                problems["producer"].append(func)
            continue
        if reads:
            if not any(t < reads[0] for t in tests) and not caller_tests_first(func):
                problems["consumer"].append(func)
            releases = [pos for f2, _r, field, _v, pos in stores if f2 == func and field in handshake]
            if releases and max(reads) > max(releases):
                problems["release"].append(func)
    return problems


def _rmw_counters(code: str) -> set[str]:
    """Fields changed only by atomic read-modify-write calls
    (``__atomic_fetch_add(&shm.overruns, 1, ...)``, ``atomic_inc(&s->drops)``):
    self-synchronised statistics, not payload published by the flag."""
    rmw = re.compile(
        r"\b(?:atomic_(?:inc|dec|add|sub|or|and|xor|nand)|__atomic_(?:fetch_\w+|\w+_fetch)"
        r"|__sync_\w+)\s*\(\s*&[\w.>\s\[\]-]*?(\w+)\s*[,)]"
    )
    out = set()
    for m in rmw.finditer(code):
        f = m.group(1)
        plain = rf"(?:\.|->)\s*{re.escape(f)}\s*(?:[-+*/|&^]?=(?!=)|\+\+|--)"
        if not re.search(plain, code):
            out.add(f)
    return out


def _atomic_accessors(code: str) -> set[str]:
    """Functions that access their first (pointer) parameter only atomically:
    ``static inline uint32_t shm_load(const uint32_t *p) { return
    __atomic_load_n(p, __ATOMIC_ACQUIRE); }``."""
    out = set()
    sig = r"\b(\w+)\s*\(\s*(?:const\s+)?(?:volatile\s+)?[\w\s]+?\*\s*(\w+)\s*[,)]"
    for m in re.finditer(sig, code):
        body = extract_function_body(code, m.group(1))
        p = re.escape(m.group(2))
        atomic_use = rf"\b(?:atomic_\w+|__atomic_\w+)\s*\(\s*{p}\s*[,)]"
        if body and re.search(atomic_use, body):
            out.add(m.group(1))
    return out


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    # one-line accessors (flag_release(v), flag_acquire()) are inlined so the
    # handshake is judged where it happens
    stripped = _inline_wrappers(strip_comments(generated_code))
    clean = strip_string_literals(stripped)
    handshake = _handshake_fields(clean)
    stores = _stores(clean)

    # Check 1: Shared memory struct defined with data + flag
    has_shared_struct = bool(re.search(
        r'struct\s+\w*(?:shared|ipc|shm)\w*\s*\{', stripped, re.IGNORECASE
    ))
    details.append(CheckDetail(
        check_name="shared_memory_struct",
        passed=has_shared_struct,
        expected="Shared memory struct defined with data and synchronization fields",
        actual="struct found" if has_shared_struct else "no shared memory struct",
        check_type="constraint",
    ))

    # Check 2: volatile or atomic on shared flag/data
    has_volatile_shared = bool(re.search(
        r'volatile\s+\w+\s+\w*(?:flag|ready|valid|new_data|status)', stripped, re.IGNORECASE
    )) or bool(re.search(
        r'atomic_t\s+\w*(?:flag|ready|valid|new_data|status)', stripped, re.IGNORECASE
    )) or any(
        re.search(
            rf"volatile\s+[\w\s]*?\b{f}\s*"
            r"(?:__\w+\s*\((?:[^()]|\([^()]*\))*\)\s*)*[;=\[]",
            clean,
        )
        or re.search(rf"\batomic_t\s+{f}\b", clean)
        or re.search(
            rf"\b(?:atomic_\w+|__atomic_\w+)\s*\(\s*&?[\w.>\s\[\]-]*\b{f}\b", clean
        )
        or any(
            re.search(rf"\b{re.escape(w)}\s*\(\s*&[\w.>\s\[\]-]*\b{f}\b", clean)
            for w in _atomic_accessors(clean)
        )
        for f in handshake
    ) or (bool(handshake) and bool(re.search(r"volatile\s+struct\s+\w+\s*\*", clean)))
    details.append(CheckDetail(
        check_name="volatile_on_shared_flags",
        passed=has_volatile_shared,
        expected="volatile or atomic_t on shared synchronization flag",
        actual="volatile/atomic found" if has_volatile_shared else "plain variable — compiler may cache, race condition",
        check_type="constraint",
    ))

    # Check 3: Producer-consumer handshake (flag set by producer, checked by consumer)
    has_flag_set = bool(re.search(r'(?:flag|ready|valid|new_data)\s*=\s*(?:1|true)', stripped, re.IGNORECASE))
    has_flag_check = bool(re.search(r'(?:while|if)\s*\([^)]*(?:flag|ready|valid|new_data)', stripped, re.IGNORECASE))
    details.append(CheckDetail(
        check_name="handshake_mechanism",
        passed=(has_flag_set and has_flag_check) or bool(handshake),
        expected="Flag-based handshake: producer sets flag, consumer checks flag",
        actual=f"set={has_flag_set}, check={has_flag_check}, fields={sorted(handshake)}",
        check_type="constraint",
    ))

    # Check 4: Consumer clears flag after reading (prevents re-read of stale data)
    has_flag_clear = bool(re.search(r'(?:flag|ready|valid|new_data)\s*=\s*(?:0|false)', stripped, re.IGNORECASE))
    # or: the handshake field is stored by both sides (producer publishes,
    # consumer hands the slot back), whatever the state values are called
    has_flag_clear = has_flag_clear or any(
        len({func for func, _r, field, _v, _p in stores if field == f and func != "main"}) >= 2
        for f in handshake
    )
    # or: a counter pair whose two fields are stored by different functions
    # (producer bumps `ready`, consumer acknowledges with `ack = ready`)
    def _storers(f: str) -> set[str]:
        return {fn for fn, _r, field, _v, _p in stores if field == f and fn != "main"}

    has_flag_clear = has_flag_clear or any(
        (_storers(a) - _storers(b)) and (_storers(b) - _storers(a))
        for a, b in _counter_pairs(clean)
    )
    details.append(CheckDetail(
        check_name="flag_cleared_after_read",
        passed=has_flag_clear,
        expected="Consumer clears flag after reading (acknowledges data consumed)",
        actual="flag cleared" if has_flag_clear else "flag never cleared — producer cannot detect consumption",
        check_type="constraint",
    ))

    # Check 5: Memory alignment on shared struct
    has_alignment = bool(re.search(
        r'__aligned|__attribute__\s*\(\s*\(\s*aligned', stripped
    )) or bool(re.search(
        r'__attribute__\s*\(\s*\(\s*section', stripped
    ))
    details.append(CheckDetail(
        check_name="shared_memory_aligned",
        passed=has_alignment,
        expected="Shared memory struct has alignment attribute (cache line or DMA safe)",
        actual="aligned" if has_alignment else "no alignment — possible cache line split or DMA issue",
        check_type="constraint",
    ))

    # Check 6: Data written BEFORE flag set (ordering correctness)
    # Find positions: data assignment should come before flag=1
    data_patterns = re.finditer(r'(?:data|value|sensor|payload|sample)\s*=', stripped, re.IGNORECASE)
    flag_set_match = re.search(r'(?:flag|ready|valid|new_data)\s*=\s*(?:1|true)', stripped, re.IGNORECASE)
    data_before_flag = False
    if flag_set_match:
        flag_pos = flag_set_match.start()
        for dm in data_patterns:
            if dm.start() < flag_pos:
                data_before_flag = True
                break
    # or: in a function that publishes the handshake field, a write to the
    # same shared object precedes the field's last store there
    if not data_before_flag:
        for f in handshake:
            for func in {fn for fn, _r, field, _v, _p in stores if field == f}:
                own = [st for st in stores if st[0] == func]
                flag_stores = [st for st in own if st[2] == f]
                last = max(flag_stores, key=lambda st: st[4])
                roots = {st[1] for st in flag_stores}
                if any(
                    st[1] in roots and st[2] != f and st[4] < last[4] for st in own
                ):
                    data_before_flag = True
    details.append(CheckDetail(
        check_name="data_before_flag",
        passed=data_before_flag,
        expected="Data written before flag set (prevents consumer reading partial data)",
        actual="correct order" if data_before_flag else "flag may be set before data is fully written",
        check_type="constraint",
    ))

    # Check 7: Memory barrier between data write and flag set: a barrier or
    # fence call, a Zephyr/C11 atomic store, or an __atomic_* / *_explicit
    # access with release (or stronger) ordering. Code only: the
    # <zephyr/sys/barrier.h> include line or a comment is not a barrier.
    has_barrier = bool(_BARRIER_CALL.search(re.sub(r"^\s*#.*$", "", clean, flags=re.MULTILINE)))
    details.append(CheckDetail(
        check_name="memory_barrier_present",
        passed=has_barrier,
        expected="Memory barrier between data write and flag set (prevents reordering)",
        actual="barrier found" if has_barrier else "no barrier — CPU/compiler may reorder writes",
        check_type="constraint",
    ))

    # Check 8: Two threads (producer + consumer)
    thread_count = len(re.findall(r'K_THREAD_DEFINE|k_thread_create', stripped))
    details.append(CheckDetail(
        check_name="two_threads_defined",
        passed=thread_count >= 2,
        expected="At least 2 threads (producer and consumer)",
        actual=f"{thread_count} threads found",
        check_type="constraint",
    ))

    # Check 9: Cross-platform contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Handshake discipline (requirements 3-5). Names and flag values are the
    # model's own: the handshake field is any shared field stored with 2+
    # constant values and tested in a condition.
    order = _handshake_order(stripped)
    producer_ok = bool(order) and not order["producer"]
    details.append(CheckDetail(
        check_name="producer_waits_for_free_slot",
        passed=producer_ok if order else True,
        expected="Producer tests the handshake flag before writing the payload",
        actual="ok" if producer_ok or not order else f"writes without checking the flag: {order['producer']}",
        check_type="constraint",
    ))
    consumer_ok = bool(order) and not order["consumer"]
    details.append(CheckDetail(
        check_name="consumer_reads_only_when_flagged",
        passed=consumer_ok if order else True,
        expected="Consumer tests the handshake flag before reading the payload",
        actual="ok" if consumer_ok or not order else f"reads without checking the flag: {order['consumer']}",
        check_type="constraint",
    ))
    release_ok = bool(order) and not order["release"]
    details.append(CheckDetail(
        check_name="consumer_releases_after_read",
        passed=release_ok if order else True,
        expected="Consumer hands the slot back only after its last payload read",
        actual="ok" if release_ok or not order else f"payload read after release: {order['release']}",
        check_type="constraint",
    ))

    return details
