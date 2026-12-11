"""Behavioral checks for DMA circular buffer."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import function_bodies, strip_string_literals
from embedeval.check_utils import strip_comments
from embedeval.check_utils import blank_comments, ordered_in_call_flow

_CALL = re.compile(r"\b(\w+)\s*\(")


def callback_reaches(code: str, apis: set[str], depth: int = 2) -> bool:
    """True when a function assigned to ``.dma_callback`` calls one of ``apis``.

    Calls into helpers are followed up to ``depth`` levels. Comments and
    string literals are ignored, so ``printk("dma_reload failed")`` is no call.
    """
    clean = strip_string_literals(code)
    bodies = dict(function_bodies(clean))
    callbacks = set(re.findall(r"\bdma_callback\s*=\s*&?\s*(\w+)", clean))

    def reach(name: str, budget: int, seen: frozenset[str]) -> bool:
        for match in _CALL.finditer(bodies.get(name, "")):
            callee = match.group(1)
            if callee in apis:
                return True
            if budget > 0 and callee in bodies and callee not in seen:
                if reach(callee, budget - 1, seen | {callee}):
                    return True
        return False

    return any(reach(cb, depth, frozenset({cb})) for cb in callbacks)


# ---------------------------------------------------------------------------
# Ping-pong buffer-state analysis (shared by dma-003 / dma-010 checks).
#
# "Phase" of a buffer-selecting expression, relative to one completion:
# 0 = the buffer the DMA just finished, 1 = the other one. A state variable
# the callback never wrote holds phase 0 (the buffer being filled = the one
# that just completed); every flip operator (``!x``, ``1 - x``, ``x ^ 1``,
# ``(x + 1) % 2``, ``x == 0``, a 0/1 or a/b ternary) toggles it. Anything
# the analysis cannot decide (constants written in if/else branches, pointer
# ternaries, struct state behind user_data) is ``None`` and never fails.
# ---------------------------------------------------------------------------

_WAIT_APIS = (
    "k_sem_take", "k_event_wait", "k_event_wait_all", "k_poll",
    "k_condvar_wait", "k_msgq_get", "k_fifo_get", "k_queue_get",
)
# Integer literals may carry U/L suffixes (``x ^ 1U``, ``x == 0U``).
_SFX = r"[uUlL]*"
_FLIP_ONCE = (
    r"!(?!=)",
    rf"(?<![\w.])1{_SFX}\s*-(?!>)",
    rf"\^\s*1{_SFX}\b",
    rf"(?<![\w.])1{_SFX}\s*\^",
    rf"==\s*0{_SFX}\b(?![xX.])",
    rf"\+\s*1{_SFX}\s*\)\s*(?:%\s*2{_SFX}|&\s*1{_SFX})\b",
)
_PATH = r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*"


def _blank_noise(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code
    )


def _norm(path: str) -> str:
    return re.sub(r"\s+", "", path)


def _split_top(text: str, sep: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def _call_args(text: str, open_paren: int) -> tuple[list[str], int]:
    """Arguments of the call whose ``(`` is at ``open_paren``; end offset."""
    depth = 0
    for i in range(open_paren, len(text)):
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            depth -= 1
            if depth == 0:
                inner = text[open_paren + 1 : i]
                return [a.strip() for a in _split_top(inner, ",")], i + 1
    return [], len(text)


def _signatures(blanked: str) -> dict[str, list[str]]:
    """Parameter names of every function definition."""
    sigs: dict[str, list[str]] = {}
    for m in re.finditer(
        r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^;{)]*)\)\s*\{", blanked, re.MULTILINE
    ):
        params = []
        for p in _split_top(m.group(2), ","):
            names = re.findall(r"[A-Za-z_]\w*", p)
            if names and names != ["void"]:
                params.append(names[-1])
        sigs[m.group(1)] = params
    return sigs


def _inline(text: str, bodies: dict, sigs: dict, depth: int, seen: frozenset) -> str:
    """Insert each local helper's body (params substituted) before the
    statement that calls it, so state written in helpers is seen in order."""
    if depth <= 0:
        return text
    out, last = [], 0
    for m in re.finditer(r"\b(\w+)\s*\(", text):
        name = m.group(1)
        if name not in bodies or name in seen:
            continue
        args, _end = _call_args(text, m.end() - 1)
        body = bodies[name]
        for param, arg in zip(sigs.get(name, []), args):
            body = re.sub(rf"\b{re.escape(param)}\b", lambda _m, a=arg: f"({a})", body)
        body = _inline(body, bodies, sigs, depth - 1, seen | {name})
        stmt = max(text.rfind(";", 0, m.start()), text.rfind("{", 0, m.start()),
                   text.rfind("}", 0, m.start())) + 1
        if stmt < last:
            continue
        out.append(text[last:stmt])
        out.append(" {" + body + "} ")
        last = stmt
    out.append(text[last:])
    return "".join(out)


class _Flow:
    """Phase evaluation over one function's flattened text."""

    def __init__(self, text: str, tracked: set[str], fixed: dict | None = None):
        self.text = text
        self.tracked = tracked
        self.fixed = fixed  # key -> phase for state written elsewhere

    def _assignments(self, key: str) -> list[tuple[int, str, str]]:
        """(pos, kind, rhs) for each write of ``key``."""
        k = r"\s*(?:\.|->)\s*".join(re.escape(p) for p in re.split(r"\.|->", key))
        found = []
        for m in re.finditer(rf"(?<![\w.>&])({k})\s*(\^=|\+=|-=|\|=|&=|=(?!=))\s*([^;]*);",
                             self.text):
            op, rhs = m.group(2), m.group(3).strip()
            if op == "=":
                found.append((m.start(), "set", rhs))
            elif op in ("^=", "+=", "-=") and re.fullmatch(r"1[uUlL]*", rhs):
                found.append((m.start(), "flip", ""))
            else:
                found.append((m.start(), "unknown", ""))
        for m in re.finditer(rf"(?:\+\+|--)\s*{k}\b|(?<![\w.>]){k}\s*(?:\+\+|--)", self.text):
            found.append((m.start(), "flip", ""))
        for m in re.finditer(rf"\b(atomic_\w+)\s*\(\s*&\s*{k}\s*[,)]", self.text):
            api = m.group(1)
            args, _ = _call_args(self.text, self.text.find("(", m.start()))
            if api == "atomic_set" and len(args) >= 2:
                found.append((m.start(), "set", args[1]))
            elif api == "atomic_cas" and len(args) >= 3:
                found.append((m.start(), "set", args[2]))
            elif api in ("atomic_inc", "atomic_dec") or (
                api in ("atomic_xor", "atomic_add", "atomic_sub")
                and len(args) >= 2 and re.fullmatch(r"1[uUlL]*", args[1])
            ):
                found.append((m.start(), "flip", ""))
            elif api not in ("atomic_get",):
                found.append((m.start(), "unknown", ""))
        return sorted(found)

    def state(self, key: str, pos: int, budget: int = 6) -> int | None:
        if self.fixed is not None:
            return self.fixed.get(key)
        writes = [w for w in self._assignments(key) if w[0] < pos]
        if not writes:
            return 0
        wpos, kind, rhs = writes[-1]
        if budget <= 0 or kind == "unknown":
            return None
        if kind == "flip":
            prev = self.state(key, wpos, budget - 1)
            return None if prev is None else 1 - prev
        return self.phase(rhs, wpos, budget - 1)

    def _local(self, name: str, pos: int) -> tuple[int, str] | None:
        last = None
        for m in re.finditer(rf"(?<![\w.>&]){re.escape(name)}\s*=(?!=)\s*([^;]*);", self.text):
            if m.start() < pos:
                last = (m.start(), m.group(1))
        return last

    def refs(self, expr: str, pos: int, budget: int = 6) -> set[str]:
        """Tracked keys ``expr`` depends on, through local variables."""
        found: set[str] = set()
        for m in re.finditer(_PATH, expr):
            key = _norm(m.group(0))
            if key in self.tracked:
                found.add(key)
            elif budget > 0 and "." not in key and "-" not in key:
                local = self._local(key, pos)
                if local:
                    found |= self.refs(local[1], local[0], budget - 1)
        return found

    def phase(self, expr: str, pos: int, budget: int = 6) -> int | None:
        expr = expr.strip()
        if budget <= 0:
            return None
        if "?" in expr:
            return self._ternary(expr, pos, budget)
        phases = set()
        for m in re.finditer(_PATH, expr):
            key = _norm(m.group(0))
            if key in self.tracked:
                phases.add(self.state(key, pos, budget - 1))
            elif "." not in key and "-" not in key:
                local = self._local(key, pos)
                if local:
                    p = self.phase(local[1], local[0], budget - 1)
                    if p is not None or self.refs(local[1], local[0]):
                        phases.add(p)
        if len(phases) != 1 or None in phases:
            return None
        flips = sum(len(re.findall(p, expr)) for p in _FLIP_ONCE)
        return (phases.pop() + flips) % 2

    def _ternary(self, expr: str, pos: int, budget: int) -> int | None:
        while expr.startswith("(") and expr.endswith(")"):
            expr = expr[1:-1].strip()
        head = _split_top(expr, "?")
        if len(head) != 2:
            return None
        tail = _split_top(head[1], ":")
        if len(tail) != 2:
            return None
        cond, a, b = head[0].strip(), tail[0].strip(), tail[1].strip()
        while cond.startswith("(") and cond.endswith(")"):
            cond = cond[1:-1].strip()
        m = re.fullmatch(r"(.+?)\s*(==|!=)\s*(.+)", cond)
        if m:
            x, op, k = m.group(1), m.group(2), m.group(3).strip()
        else:
            x, op, k = cond, "!=", "0"
        if op == "!=":
            a, b = b, a  # now: x == k ? a : b
        px = self.phase(x, pos, budget - 1)
        if px is None:
            return None
        if _norm(a) == _norm(k):
            return px
        if _norm(b) == _norm(k):
            return 1 - px
        try:
            kv, av, bv = int(k, 0), int(a, 0), int(b, 0)
        except ValueError:
            return None
        f0 = av if kv == 0 else bv
        f1 = av if kv == 1 else bv
        if (f0, f1) == (0, 1):
            return px
        if (f0, f1) == (1, 0):
            return 1 - px
        return None


def _file_scope_names(blanked: str) -> set[str]:
    """Identifiers declared outside every function body."""
    out, depth, i = [], 0, 0
    for m in re.finditer(r"[{}]", blanked):
        if depth == 0:
            out.append(blanked[i : m.start()])
        depth += 1 if m.group(0) == "{" else -1
        depth = max(depth, 0)
        i = m.end()
    if depth == 0:
        out.append(blanked[i:])
    text = " ".join(out)
    names = set(re.findall(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*(?:=|;|,)", text))
    names |= set(re.findall(r"\bK_\w+_DEFINE\s*\(\s*(\w+)", text))
    names |= set(re.findall(r"\bATOMIC_DEFINE\s*\(\s*(\w+)", text))
    return names


def pingpong_model(code: str) -> dict | None:
    """Flattened callback text, its tracked state and the reload targets."""
    blanked = _blank_noise(code)
    bodies = dict(function_bodies(blanked))
    sigs = _signatures(blanked)
    callbacks = [cb for cb in dict.fromkeys(
        re.findall(r"\bdma_callback\s*=\s*&?\s*(\w+)", blanked)) if cb in bodies]
    if not callbacks:
        return None
    scope = _file_scope_names(blanked)
    flats = {cb: _inline(bodies[cb], bodies, sigs, 2, frozenset({cb})) for cb in callbacks}
    tracked: set[str] = set()
    for flat in flats.values():
        for m in re.finditer(
            rf"(?<![\w.>&])({_PATH})\s*(?:\^=|\+=|-=|\|=|&=|=(?!=)|\+\+|--)"
            rf"|(?:\+\+|--)\s*({_PATH})"
            rf"|\batomic_(?!get\b)\w+\s*\(\s*&\s*({_PATH})",
            flat,
        ):
            key = _norm(m.group(1) or m.group(2) or m.group(3))
            if re.split(r"\.|->", key)[0] in scope:
                tracked.add(key)
    reloads = []  # (callback, pos, dest expression)
    for cb, flat in flats.items():
        for m in re.finditer(r"\bdma_reload\s*\(", flat):
            args, _ = _call_args(flat, m.end() - 1)
            if len(args) >= 4:
                reloads.append((cb, m.start(), args[3]))
        for m in re.finditer(r"\bdest_address\s*=\s*([^;,}]+)", flat):
            reloads.append((cb, m.start(), m.group(1)))
    return {"blanked": blanked, "bodies": bodies, "sigs": sigs, "flats": flats,
            "tracked": tracked, "reloads": reloads}


def callback_tracks_active_buffer(code: str) -> bool:
    """The buffer the callback re-arms is chosen by state the callback updates."""
    model = pingpong_model(code)
    if model is None or not model["reloads"]:
        return True  # no re-arm to judge; other checks fail that
    for cb, pos, dest in model["reloads"]:
        flow = _Flow(model["flats"][cb], model["tracked"])
        if flow.refs(dest, pos):
            return True
    return False


def reload_targets_other_buffer(code: str) -> bool:
    """No re-arm can be shown to point at the buffer that just completed."""
    model = pingpong_model(code)
    if model is None:
        return True
    for cb, pos, dest in model["reloads"]:
        flow = _Flow(model["flats"][cb], model["tracked"])
        if flow.phase(dest, pos) == 0:
            return False
    return True


def main_reads_completed_buffer(code: str) -> bool:
    """After waking, the thread does not read only the buffer being filled.

    Fails only when every statement after the wait that depends on the
    callback's buffer state provably selects the active (phase 1) buffer.
    """
    model = pingpong_model(code)
    if model is None or not model["tracked"]:
        return True
    final: dict[str, int | None] = {}
    for key in model["tracked"]:
        vals = {_Flow(flat, model["tracked"]).state(key, len(flat))
                for flat in model["flats"].values()}
        final[key] = vals.pop() if len(vals) == 1 else None
    verdicts = []
    for name, body in model["bodies"].items():
        if name in model["flats"]:
            continue
        flat = _inline(body, model["bodies"], model["sigs"], 2, frozenset({name}))
        waits = [m.start() for m in re.finditer(
            r"\b(?:%s)\s*\(" % "|".join(_WAIT_APIS), flat)]
        if not waits:
            continue
        flow = _Flow(flat, model["tracked"], fixed=final)
        start = waits[0]
        for stmt in re.finditer(r"[^;{}]+", flat[start:]):
            pos = start + stmt.start()
            if not flow.refs(stmt.group(0), pos):
                continue
            verdicts.append(flow.phase(re.sub(r"^.*?(?<![=!<>])=(?!=)", "", stmt.group(0), count=1)
                                       if re.search(r"(?<![=!<>])=(?!=)", stmt.group(0))
                                       else stmt.group(0), pos))
    if not verdicts or None in verdicts:
        return True
    return 0 in verdicts


_SIGNAL_APIS = {
    "k_sem_give", "k_event_post", "k_event_set", "k_event_set_masked",
    "k_poll_signal_raise", "k_condvar_signal", "k_condvar_broadcast",
    "k_msgq_put", "k_fifo_put", "k_lifo_put", "k_queue_append", "k_queue_prepend",
    "k_work_submit", "k_work_submit_to_queue", "k_thread_resume", "k_wakeup",
    "atomic_set", "atomic_inc", "atomic_add", "atomic_or", "atomic_set_bit",
    "atomic_cas", "atomic_xor",
}
_READY_USE_APIS = ["dma_config", "dma_configure", "dma_start", "dma_reload"]


def device_ready_checked_before_use(code: str) -> bool:
    """device_is_ready() is called, its result tested, before the DMA is used."""
    clean = _blank_noise(code)
    tested = re.search(
        r"(?:[(!=&|?]|\breturn)\s*device_is_ready\s*\(", clean
    )
    return bool(tested) and ordered_in_call_flow(
        code, ["device_is_ready"], _READY_USE_APIS
    )


def _block_bounds(text: str, pos: int) -> tuple[int, int]:
    """(open, close) offsets of the innermost ``{...}`` containing ``pos``."""
    depth = 0
    for i in range(pos - 1, -1, -1):
        if text[i] == "}":
            depth += 1
        elif text[i] == "{":
            if depth == 0:
                close = i
                d = 0
                for j in range(i, len(text)):
                    d += {"{": 1, "}": -1}.get(text[j], 0)
                    if d == 0:
                        close = j
                        break
                return i, close
            depth -= 1
    return 0, len(text)


def _is_bail_block(text: str, pos: int) -> bool:
    """``pos`` sits in an if-body (braced or not) that returns: an error path."""
    stmt = max(text.rfind(";", 0, pos), text.rfind("{", 0, pos), text.rfind("}", 0, pos))
    if re.search(r"\bif\s*\(.*\)\s*$", text[stmt + 1 : pos], re.DOTALL) and re.match(
        r"[^;]*;\s*return\b", text[pos:]
    ):
        return True
    open_, close = _block_bounds(text, pos)
    head = text[: open_].rstrip()
    if not head.endswith(")"):
        return False
    depth, i = 0, len(head) - 1
    while i >= 0:
        depth += {")": 1, "(": -1}.get(head[i], 0)
        if depth == 0:
            break
        i -= 1
    if not re.search(r"\bif\s*$", head[:i]):
        return False
    body = text[open_ + 1 : close]
    return bool(re.search(r"\breturn\b", body))


def dma_stopped_after_processing(code: str) -> bool:
    """dma_stop() runs on the normal path, not only inside error bail-outs.

    A stop reached through a helper counts at the helper's call site. Sites
    are judged in root functions (main, thread entries, callbacks): those no
    other function calls.
    """
    clean = _blank_noise(code)
    bodies = dict(function_bodies(clean))
    stoppers = {"dma_stop"}
    for _ in range(3):
        for name, body in bodies.items():
            if any(re.search(rf"\b{s}\s*\(", body) for s in stoppers if s != name):
                stoppers.add(name)
    called = {m.group(1) for body in bodies.values()
              for m in re.finditer(r"\b(\w+)\s*\(", body)}
    for name, body in bodies.items():
        if name in called:
            continue
        for m in re.finditer(r"\b(\w+)\s*\(", body):
            if m.group(1) in stoppers and m.group(1) != name:
                if not _is_bail_block(body, m.start()):
                    return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA circular buffer behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: dma_reload() reached from the DMA completion callback.
    # The callback is whatever function is assigned to .dma_callback (any
    # name), and the reload may sit in a helper the callback calls.
    reload_in_callback = callback_reaches(generated_code, {"dma_reload"})
    details.append(
        CheckDetail(
            check_name="reload_in_callback",
            passed=reload_in_callback,
            expected="dma_reload() called from within DMA callback",
            actual="correct" if reload_in_callback else "missing or outside callback",
            check_type="constraint",
        )
    )

    # Check 2: circular mode enabled -- dma_config.cyclic = 1, or both
    # source_reload_en and dest_reload_en = 1 in the block config (the form the
    # STM32/LPC/Smartbond drivers map to circular mode). Any spacing.
    def _set_true(field: str) -> bool:
        return bool(re.search(
            rf"\b{field}\s*=\s*(?:1[uU]?|true)\b",
            strip_string_literals(strip_comments(generated_code)),
        ))

    has_cyclic_one = _set_true("cyclic") or (
        _set_true("source_reload_en") and _set_true("dest_reload_en")
    )
    details.append(
        CheckDetail(
            check_name="cyclic_enabled",
            passed=has_cyclic_one,
            expected="cyclic = 1, or source_reload_en = dest_reload_en = 1",
            actual="present" if has_cyclic_one else "missing or zero",
            check_type="constraint",
        )
    )

    # Check 3: Ping-pong or alternating buffer used (two destination buffers)
    has_two_bufs = (
        (scoped_contains(generated_code, 'buf_a', scope='code_only') and scoped_contains(generated_code, 'buf_b', scope='code_only'))
        or (scoped_contains(generated_code, 'ping', scope='code_only') and scoped_contains(generated_code, 'pong', scope='code_only'))
        or generated_code.count("dst_buf") >= 2
        or (scoped_contains(generated_code, 'buf[0]', scope='code_only') and scoped_contains(generated_code, 'buf[1]', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="ping_pong_buffers",
            passed=has_two_bufs,
            expected="Two alternating destination buffers (ping-pong) for circular DMA",
            actual="present" if has_two_bufs else "missing - single buffer risks overflow",
            check_type="constraint",
        )
    )

    # Check 4: dma_stop() called to terminate
    has_stop = scoped_contains(generated_code, 'dma_stop', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_stop_called",
            passed=has_stop,
            expected="dma_stop() called to terminate circular DMA",
            actual="present" if has_stop else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Error handling on dma_config / dma_start
    has_error_check = scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_error_handling",
            passed=has_error_check,
            expected="Error checking on DMA API return values",
            actual="present" if has_error_check else "missing",
            check_type="constraint",
        )
    )

    # Safety checks: readiness, buffer tracking, signalling, final stop.
    ready = device_ready_checked_before_use(generated_code)
    details.append(CheckDetail(
        check_name="device_ready_before_use",
        passed=ready,
        expected="device_is_ready() tested before the DMA channel is configured/started",
        actual="checked" if ready else "missing or after first use",
        check_type="constraint",
    ))

    tracked = callback_tracks_active_buffer(generated_code)
    details.append(CheckDetail(
        check_name="callback_tracks_active_buffer",
        passed=tracked,
        expected="the re-armed buffer is chosen by state the callback updates on each completion",
        actual="tracked" if tracked else "reload target never changes (active buffer not tracked)",
        check_type="constraint",
    ))

    other = reload_targets_other_buffer(generated_code)
    details.append(CheckDetail(
        check_name="reload_targets_next_buffer",
        passed=other,
        expected="callback reloads the DMA into the other buffer, not the one that just completed",
        actual="next buffer" if other else "reload re-targets the buffer that just completed",
        check_type="constraint",
    ))

    signals = callback_reaches(generated_code, _SIGNAL_APIS)
    details.append(CheckDetail(
        check_name="callback_signals_main_thread",
        passed=signals,
        expected="completion callback signals the main thread (semaphore, event, poll signal, queue, atomic flag)",
        actual="signals" if signals else "callback never signals the main thread",
        check_type="constraint",
    ))

    stopped = dma_stopped_after_processing(generated_code)
    details.append(CheckDetail(
        check_name="dma_stopped_after_transfers",
        passed=stopped,
        expected="dma_stop() on the normal path after the transfers, not only on error paths",
        actual="stopped" if stopped else "circular DMA left running after the loop",
        check_type="constraint",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
