"""Behavioral checks for dual-channel watchdog application."""

import ast
import re

from embedeval.models import CheckDetail
from embedeval.check_utils import _loop_body_spans, blank_comments, ordered_in_call_flow
from embedeval.check_utils import (
    api_called_repeatedly,
    check_no_cross_platform_apis,
    find_in_code,
    function_bodies,
    resolve_define,
    scoped_contains,
    strip_comments,
    strip_string_literals,
)


def _noise_free(code: str) -> str:
    return strip_string_literals(strip_comments(code))


def _installers(code: str, depth: int = 2) -> set[str]:
    """wdt_install_timeout / task_wdt_add plus every helper that calls them."""
    bodies = function_bodies(_noise_free(code))
    names = {"wdt_install_timeout", "task_wdt_add"}
    for _ in range(depth):
        names |= {
            name
            for name, body in bodies
            if name != "main" and any(re.search(rf"\b{n}\s*\(", body) for n in names)
        }
    return names


def _channel_id_targets(code: str) -> set[str]:
    """Distinct places installed channel IDs are stored (``x = installer(...)``).

    Installer helpers are followed, so ``fast = install_channel(...)`` counts.
    An array slot indexed by a variable (``ids[i] = ...`` in a loop) counts as
    two slots; two writes to the same scalar count once.
    """
    clean = _noise_free(code)
    alt = "|".join(sorted(re.escape(n) for n in _installers(code)))
    targets: set[str] = set()
    for match in re.finditer(rf"([\w.\->]+(?:\[[^\]]*\])?)\s*=\s*(?:{alt})\s*\(", clean):
        lhs = re.sub(r"\s+", "", match.group(1))
        if re.search(r"\[[A-Za-z_]\w*\]", lhs):
            targets |= {lhs + "#0", lhs + "#1"}
        else:
            targets.add(lhs)
    return targets


def _call_args(code: str, api: str) -> list[list[str]]:
    """Top-level argument texts of every ``api(...)`` call site."""
    calls: list[list[str]] = []
    for match in re.finditer(rf"\b{re.escape(api)}\s*\(", code):
        before = code[: match.start()].rstrip()
        if re.search(r"[\w*]$", before) and not re.search(r"\b(?:return|else)$", before):
            continue  # definition or prototype, not a call
        depth, args, cur = 1, [], ""
        for ch in code[match.end():]:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append(cur.strip())
                    break
            if ch == "," and depth == 1:
                args.append(cur.strip())
                cur = ""
                continue
            cur += ch
        calls.append(args)
    return calls


def _timeout_value(code: str, expr: str) -> int | str:
    expr = expr.strip()
    value = resolve_define(code, expr) if re.fullmatch(r"[A-Za-z_]\w*", expr) else None
    if value is None and re.fullmatch(r"\d+[uUlL]*", expr):
        value = int(re.sub(r"[uUlL]+$", "", expr))
    return value if value is not None else expr


def _channel_timeouts(code: str) -> set[int | str]:
    """Every window.max a channel is installed with.

    ``.max = <helper parameter>`` is resolved to the argument passed at each
    call site of that helper; ``.max = table[i]`` to the table's initialiser.
    Unresolvable expressions are kept as text.
    """
    clean = _noise_free(code)
    values: set[int | str] = set()

    def _add(expr: str, params: list[str], func: str | None) -> None:
        table = re.fullmatch(r"(\w+)\s*\[[^\]]*\](?:\.\w+)?", expr)
        if func and expr in params:
            k = params.index(expr)
            for args in _call_args(clean, func):
                if k < len(args):
                    values.add(_timeout_value(clean, args[k]))
        elif table:
            init = re.search(
                rf"\b{re.escape(table.group(1))}\s*\[[^\]]*\]\s*=\s*\{{(.*?)\}}\s*;",
                clean,
                re.DOTALL,
            )
            if not init:
                values.add(expr)
                return
            items = re.findall(r"\.max\s*=\s*(\w+)", init.group(1)) or [
                item.strip() for item in init.group(1).split(",") if item.strip()
            ]
            values.update(_timeout_value(clean, item) for item in items)
        else:
            values.add(_timeout_value(clean, expr))

    outside = clean
    for name, body in function_bodies(clean):
        sig = re.search(rf"\b{re.escape(name)}\s*\(([^)]*)\)\s*\{{", clean)
        params = [
            (re.findall(r"(\w+)\s*$", p.strip()) or [""])[0]
            for p in (sig.group(1).split(",") if sig else [])
        ]
        for match in re.finditer(r"\.max\s*=\s*([^,}\n;]+)", body):
            _add(match.group(1).strip(), params, name)
        outside = outside.replace(body, "")
    for match in re.finditer(r"\.max\s*=\s*([^,}\n;]+)", outside):
        _add(match.group(1).strip(), [], None)
    return values



def _thread_entry_args(clean: str) -> dict[str, list[list[str]]]:
    """p1..p3 arguments of every K_THREAD_DEFINE / k_thread_create, by entry."""
    out: dict[str, list[list[str]]] = {}
    for api, entry, first in (("K_THREAD_DEFINE", 2, 3), ("k_thread_create", 3, 4)):
        for args in _call_args(clean, api):
            if len(args) >= first + 3:
                name = re.sub(r"[^\w]", "", args[entry])
                out.setdefault(name, []).append(args[first : first + 3])
    return out


def _fed_channels(code: str, depth: int = 2) -> set[str]:
    """Distinct channel expressions fed along the flow.

    ``wdt_feed(dev, ch)`` and Zephyr's task watchdog ``task_wdt_feed(ch)``
    both count. A feed inside a helper whose channel argument is one of its
    parameters resolves to the arguments at that helper's call sites (up to
    ``depth`` levels). A feed of ``task->channel_id`` in a thread entry whose
    ``task`` comes from a thread parameter resolves to the objects passed to
    each thread (``&fast_task`` -> ``fast_task.channel_id``). An array slot
    indexed by a variable (``ids[i]`` in a loop) counts as two channels.
    """
    clean = _noise_free(code)
    sigs = {}
    for name, _body in function_bodies(clean):
        sig = re.search(rf"\b{re.escape(name)}\s*\(([^)]*)\)\s*\{{", clean)
        sigs[name] = [
            (re.findall(r"(\w+)\s*$", p.strip()) or [""])[0]
            for p in (sig.group(1).split(",") if sig else [])
        ]
    bodies = dict(function_bodies(clean))
    thread_args = _thread_entry_args(clean)

    def via_thread_arg(func: str, expr: str) -> set[str]:
        m = re.fullmatch(r"(\w+)(?:->|\.)(.+)", expr)
        if not m or func not in thread_args:
            return set()
        root, rest = m.group(1), m.group(2)
        params = sigs.get(func, [])
        if root not in params:
            alias = re.search(
                rf"\b{re.escape(root)}\s*=\s*(?:\([^()]*\)\s*)?(\w+)\s*;", bodies[func]
            )
            root = alias.group(1) if alias else root
        if root not in params or params.index(root) > 2:
            return set()
        k = params.index(root)
        out = set()
        for targs in thread_args[func]:
            arg = re.sub(r"\s+", "", targs[k])
            out.add(f"{arg[1:]}.{rest}" if arg.startswith("&") else f"{arg}->{rest}")
        return out

    def resolve(func: str, arg_index: int, budget: int) -> set[str]:
        out: set[str] = set()
        for name, body in bodies.items():
            for args in _call_args(body, func):
                if arg_index >= len(args):
                    continue
                expr = re.sub(r"\s+", "", args[arg_index])
                ident = expr.lstrip("&*")
                if budget > 0 and name != "main" and ident in sigs.get(name, []):
                    out |= resolve(name, sigs[name].index(ident), budget - 1)
                elif via_thread_arg(name, expr):
                    out |= via_thread_arg(name, expr)
                elif re.search(r"\[[A-Za-z_]\w*\]", expr):
                    out |= {expr + "#0", expr + "#1"}
                else:
                    out.add(expr)
        return out

    return resolve("wdt_feed", 1, depth) | resolve("task_wdt_feed", 0, depth)


def _value_of(clean: str, expr: str) -> int | str:
    """``_timeout_value`` that also reads ``obj.field`` from a designated
    initialiser (``static struct t fast = { .timeout_ms = FAST_MS };``)."""
    expr = expr.strip()
    member = re.fullmatch(r"&?(\w+)\s*(?:\.|->)\s*(\w+)", expr)
    if member:
        init = re.search(
            rf"\b{re.escape(member.group(1))}\s*=\s*\{{(.*?)\}}\s*;", clean, re.DOTALL
        )
        field = init and re.search(
            rf"\.\s*{re.escape(member.group(2))}\s*=\s*([^,}}]+)", init.group(1)
        )
        if field:
            return _timeout_value(clean, field.group(1))
    return _timeout_value(clean, expr)


def _task_wdt_timeouts(code: str) -> set[int | str]:
    """Reload periods passed to task_wdt_add(), resolved where possible.

    A period that is a parameter of the enclosing helper, or a field of one
    (``task_wdt_add(task->timeout_ms, ...)`` in ``add_channel(struct t *task)``),
    is resolved at each call of the helper (``add_channel(&slow_task)`` ->
    ``slow_task``'s ``.timeout_ms`` initialiser).
    """
    clean = _noise_free(code)
    values: set[int | str] = set()
    for name, body in function_bodies(clean):
        sig = re.search(rf"\b{re.escape(name)}\s*\(([^)]*)\)\s*\{{", clean)
        params = [
            (re.findall(r"(\w+)\s*$", p.strip()) or [""])[0]
            for p in (sig.group(1).split(",") if sig else [])
        ]
        for args in _call_args(body, "task_wdt_add"):
            if not args:
                continue
            expr = args[0].strip()
            member = re.fullmatch(r"(\w+)\s*(?:\.|->)\s*(\w+)", expr)
            root = member.group(1) if member else expr
            if root in params and name != "main":
                k = params.index(root)
                for call in _call_args(clean, name):
                    if k < len(call):
                        arg = re.sub(r"^&\s*", "", call[k].strip())
                        target = f"{arg}.{member.group(2)}" if member else arg
                        values.add(_value_of(clean, target))
            else:
                values.add(_value_of(clean, expr))
    return values


def _task_wdt_channels_reset(code: str) -> bool:
    """Two task watchdog channels whose expiry resets the system.

    task_wdt_add(period, NULL, ...) resets via the task watchdog itself; a
    callback must reach sys_reboot() (or a helper that does).
    """
    clean = _noise_free(code)
    if not api_called_repeatedly(code, "task_wdt_add"):
        return False
    bodies = dict(function_bodies(clean))

    def reboots(name: str, budget: int = 2) -> bool:
        body = bodies.get(name, "")
        if re.search(r"\bsys_reboot\s*\(", body):
            return True
        return budget > 0 and any(
            reboots(c, budget - 1)
            for c in re.findall(r"\b(\w+)\s*\(", body)
            if c in bodies
        )

    for args in _call_args(clean, "task_wdt_add"):
        cb = re.sub(r"[\s&()]", "", args[1]) if len(args) > 1 else ""
        if cb not in ("NULL", "0") and not reboots(cb):
            return False
    return True


def _if_blocks(text: str, keyword: str = "if") -> list[tuple[str, str]]:
    """(condition, block) of every ``if`` (or ``keyword``) in ``text``."""
    out = []
    for m in re.finditer(rf"\b{keyword}\s*\(", text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        cond = text[m.end() : i - 1]
        rest = text[i:].lstrip()
        if rest.startswith("{"):
            depth, j = 0, 0
            for j, ch in enumerate(rest):
                depth += {"{": 1, "}": -1}.get(ch, 0)
                if depth == 0:
                    break
            out.append((cond, rest[: j + 1]))
        else:
            out.append((cond, rest.split(";", 1)[0]))
    return out


def _software_deadline(code: str) -> bool:
    """Software gives one hardware channel a deadline of its own.

    Either a reset when an elapsed count passes a limit (``if (age_ms >=
    task->timeout_ms) sys_reboot(...)``), or a feed withheld unless a
    variable written by another function (the supervised thread's check-in)
    says it may (``if (atomic_get(&slow_budget) > 0) feed(slow)``). A feed
    gated only on the feeding function's own loop counter is not one.
    """
    clean = _noise_free(code)
    bodies = dict(function_bodies(clean))
    feeders = {"wdt_feed"}
    for _ in range(2):
        feeders |= {
            n for n, b in bodies.items()
            if n != "main" and any(re.search(rf"\b{f}\s*\(", b) for f in feeders)
        }
    # A k_timer whose expiry reboots, re-armed by the supervised code (outside
    # main) on every check-in, is a software watchdog with its own deadline.
    def reboots(name: str, budget: int = 2) -> bool:
        body = bodies.get(name, "")
        if re.search(r"\bsys_reboot\s*\(", body):
            return True
        return budget > 0 and any(
            reboots(c, budget - 1)
            for c in re.findall(r"\b(\w+)\s*\(", body)
            if c in bodies
        )

    for m in re.finditer(
        r"\bK_TIMER_DEFINE\s*\(\s*(\w+)\s*,\s*(\w+)|\bk_timer_init\s*\(\s*&\s*(\w+)\s*,\s*(\w+)",
        clean,
    ):
        timer, expiry = m.group(1) or m.group(3), m.group(2) or m.group(4)
        if not (expiry in bodies and reboots(expiry)):
            continue
        start = re.compile(rf"\bk_timer_start\s*\(\s*&\s*{re.escape(timer)}\b")
        rearmed = any(
            start.search(b) for n, b in bodies.items() if n not in ("main", expiry)
        ) or any(
            s0 < m2.start() < e0
            for m2 in start.finditer(clean)
            for s0, e0 in _loop_body_spans(clean)
        )
        if rearmed:
            return True
    for func, body in bodies.items():
        # a feed loop that runs only while another function's check-in allows
        # (`while (atomic_inc(&slow_age) < LIMIT) { feed(slow); ... }`) gates
        # the feed the same way an `if` does
        loops = [(c, b) for c, b in _if_blocks(body, "while") if re.search(r"[<>]", c)]
        for cond, block in _if_blocks(body) + loops:
            reboot = re.search(r"\bsys_reboot\s*\(", block)
            if reboot and re.search(r"(?<![-<>])>(?!>)", cond):
                return True
            if not any(re.search(rf"\b{f}\s*\(", block) for f in feeders):
                continue
            for ident in set(re.findall(r"\b([A-Za-z_]\w*)\b(?!\s*\()", cond)):
                writes = re.compile(
                    rf"\b{ident}\s*(?:[-+*/|&]?=(?!=)|\+\+|--)"
                    rf"|\batomic_(?:set|inc|dec|add|sub|or|and|clear|cas)\s*\(\s*&\s*{ident}\b"
                )
                if any(writes.search(b) for n, b in bodies.items() if n != func):
                    return True
    return False


# --- Watchdog timing relations (feed period vs timeout) ---------------------
# A watchdog fed more slowly than its timeout resets the board in normal
# operation. These helpers compare the two as values: #defines, const
# variables, constant expressions, K_MSEC/K_SECONDS/k_msleep arguments and
# install-helper parameters are resolved; anything unresolvable is ignored, so
# the relation can only fail on code whose timing is provably wrong.
#
# A feed site's period lower bound is the sum of the sleeps that run on every
# iteration of its innermost loop (top level of the loop body, before any
# `continue`), raised by a recognised rate guard around the feed: a counter
# test (`n % N == 0`, counter bumped once per iteration -> N iterations), an
# elapsed-time test (`now - last >= P`, `last` updated in the block) or a
# deadline (`now >= next`, `next += P` in the block). Feeds driven from timer
# or work callbacks are not modelled (the relation is then skipped).

_WT_CAST = re.compile(
    r"\(\s*(?:const\s+)?(?:unsigned\s+|signed\s+)?"
    r"(?:u?int(?:8|16|32|64)_t|int|long(?:\s+long)?|unsigned|size_t|k_ticks_t)\s*\)"
)
_WT_BUILTIN = {"MSEC_PER_SEC": 1000, "USEC_PER_MSEC": 1000, "USEC_PER_SEC": 1000000}
_WT_OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a // b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}
_WT_SCALE = {
    "K_MSEC": 1.0, "K_SECONDS": 1000.0, "K_USEC": 0.001, "K_MINUTES": 60000.0,
    "K_HOURS": 3600000.0, "SYS_TIMEOUT_MS": 1.0,
}
_WT_SLEEP = re.compile(r"\b(k_msleep|k_sleep|k_usleep|k_busy_wait)\s*\(")
_WT_CALLBACK_APIS = (
    r"K_TIMER_DEFINE|k_timer_init|K_WORK_DEFINE|K_WORK_DELAYABLE_DEFINE"
    r"|k_work_init|k_work_init_delayable|IRQ_CONNECT|IRQ_DIRECT_CONNECT"
)


def _wt_blank(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code
    )


def _wt_close(code: str, open_pos: int) -> int:
    """Index of the bracket matching the one at open_pos (or len(code))."""
    pair = {"(": ")", "{": "}", "[": "]"}
    open_ch = code[open_pos]
    close_ch = pair[open_ch]
    depth = 0
    for i in range(open_pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _wt_split_args(text: str) -> list[str]:
    """Split a comma-separated argument text at top level."""
    args, cur, depth = [], "", 0
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        args.append(cur.strip())
    return args


def _wt_calls(code: str, name: str) -> list[tuple[int, list[str]]]:
    """(offset, args) of every call of ``name`` (definitions/prototypes skipped)."""
    out = []
    for m in re.finditer(rf"\b{re.escape(name)}\s*\(", code):
        before = code[: m.start()].rstrip()
        if re.search(r"[\w*]$", before) and not re.search(r"\b(?:return|else)$", before):
            continue
        close = _wt_close(code, m.end() - 1)
        out.append((m.start(), _wt_split_args(code[m.end():close])))
    return out


def _wt_value_text(code: str, name: str) -> str | None:
    """Text a named constant stands for (#define, const variable or enum)."""
    n = re.escape(name)
    m = re.search(rf"^[ \t]*#[ \t]*define[ \t]+{n}[ \t]+([^\n]+)", code, re.MULTILINE)
    if m:
        return m.group(1).strip()
    m = re.search(rf"\bconst\b[^;=(){{}}]*\b{n}\s*=\s*([^;]+);", code)
    if m:
        return m.group(1).strip()
    for e in re.finditer(r"\benum\b[^{;]*\{([^}]*)\}", code):
        m = re.search(rf"\b{n}\s*=\s*([^,]+)", e.group(1))
        if m:
            return m.group(1).strip()
    return None


def _wt_int(code: str, expr: str, depth: int = 6) -> int | None:
    """Integer value of a C constant expression (macros/consts expanded)."""
    if depth < 0 or expr is None:
        return None
    expr = _WT_CAST.sub("", expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    expr = re.sub(r"\b0[xX][0-9a-fA-F]+\b", lambda m: str(int(m.group(0), 16)), expr)
    if re.search(r"\bfalse\b", expr):
        expr = re.sub(r"\bfalse\b", "0", expr)
    if re.search(r"\btrue\b", expr):
        expr = re.sub(r"\btrue\b", "1", expr)

    def _expand(m: "re.Match[str]") -> str:
        name = m.group(0)
        if name in _WT_BUILTIN:
            return str(_WT_BUILTIN[name])
        value = _wt_int(code, _wt_value_text(code, name) or "", depth - 1)
        return "None" if value is None else f"({value})"

    expr = re.sub(r"\b[A-Za-z_]\w*\b", _expand, expr).strip()
    if not expr:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def _walk(node):
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = _walk(node.operand)
            return None if inner is None else (-inner if isinstance(node.op, ast.USub) else inner)
        if isinstance(node, ast.BinOp) and type(node.op) in _WT_OPS:
            left, right = _walk(node.left), _walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                return None
            return _WT_OPS[type(node.op)](left, right)
        return None

    return _walk(tree)


def _wt_timeout_ms(code: str, arg: str, depth: int = 4) -> float | None:
    """Milliseconds of a k_timeout_t expression; None if unknown or K_FOREVER."""
    arg = arg.strip()
    while arg.startswith("(") and _wt_close(arg, 0) == len(arg) - 1:
        arg = arg[1:-1].strip()
    if arg == "K_NO_WAIT":
        return 0.0
    m = re.fullmatch(r"(\w+)\s*\((.*)\)", arg, re.DOTALL)
    if m and m.group(1) in _WT_SCALE:
        value = _wt_int(code, m.group(2))
        return None if value is None else value * _WT_SCALE[m.group(1)]
    if depth > 0 and re.fullmatch(r"[A-Za-z_]\w*", arg):
        text = _wt_value_text(code, arg)
        if text:
            return _wt_timeout_ms(code, text, depth - 1)
    return None


def _wt_sleep_ms(code: str, api: str, args: list[str]) -> float | None:
    if not args:
        return None
    if api == "k_sleep":
        return _wt_timeout_ms(code, args[0])
    value = _wt_int(code, args[0])
    if value is None:
        return None
    return float(value) if api == "k_msleep" else value / 1000.0


def _wt_functions(code: str) -> list[tuple[str, list[str], int, int]]:
    """(name, parameter names, body start, body end) of each function."""
    sig = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^;{]*?)\)\s*\{", re.MULTILINE | re.DOTALL)
    out = []
    for m in sig.finditer(code):
        if m.group(1) in ("if", "for", "while", "switch"):
            continue
        params = [(re.findall(r"(\w+)\s*(?:\[[^\]]*\])?\s*$", p.strip()) or [""])[0] for p in m.group(2).split(",")]
        out.append((m.group(1), params, m.end() - 1, _wt_close(code, m.end() - 1)))
    return out


def _wt_loops(code: str) -> list[dict]:
    """Every for/while/do loop: header text and body span."""
    loops = []
    for m in re.finditer(r"\b(for|while)\s*\(|\bdo\b", code):
        header = ""
        pos = m.end()
        if m.group(1):
            close = _wt_close(code, m.end() - 1)
            header = code[m.end():close]
            pos = close + 1
        while pos < len(code) and code[pos].isspace():
            pos += 1
        if pos >= len(code) or code[pos] == ";":
            continue
        if code[pos] == "{":
            end = _wt_close(code, pos)
        else:
            end = code.find(";", pos)
            end = len(code) if end == -1 else end
        loops.append({"kw": m.group(1) or "do", "header": header, "start": pos, "end": end})
    return loops


def _wt_innermost_loop(loops: list[dict], pos: int) -> dict | None:
    inside = [lp for lp in loops if lp["start"] < pos <= lp["end"]]
    return min(inside, key=lambda lp: lp["end"] - lp["start"]) if inside else None


def _wt_open_blocks(code: str, start: int, pos: int) -> list[int]:
    """Unclosed '{' offsets strictly between start and pos (outermost first)."""
    stack = []
    for i in range(start + 1, pos):
        if code[i] == "{":
            stack.append(i)
        elif code[i] == "}" and stack:
            stack.pop()
    return stack


def _wt_stmt_prefix(code: str, start: int, pos: int) -> str:
    """Text of the statement containing pos, from its start up to pos."""
    i = pos - 1
    depth = 0
    while i > start:
        ch = code[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth -= 1
        elif depth == 0 and ch in ";{}":
            break
        i -= 1
    return code[i + 1:pos]


_WT_CONTROL = re.compile(r"^\s*(?:else\b|if\s*\(|case\b|default\b|for\s*\(|while\s*\(|switch\s*\(|do\b)")


def _wt_top_level(code: str, loop: dict, pos: int, loops: list[dict]) -> bool:
    """pos runs on every iteration of loop (no enclosing block or control)."""
    if any(lp is not loop and loop["start"] < lp["start"] < pos <= lp["end"] for lp in loops):
        return False
    if _wt_open_blocks(code, loop["start"], pos):
        return False
    return not _WT_CONTROL.search(_wt_stmt_prefix(code, loop["start"], pos))


def _wt_loop_floor(code: str, loop: dict, loops: list[dict]) -> float:
    """Sleep time every iteration of loop certainly spends (ms)."""
    body_end = loop["end"]
    cont = re.compile(r"\b(?:continue|goto)\b")
    for m in cont.finditer(code, loop["start"], loop["end"]):
        if _wt_innermost_loop(loops, m.start()) is loop:
            body_end = m.start()
            break
    total = 0.0
    for m in _WT_SLEEP.finditer(code, loop["start"], body_end):
        if not _wt_top_level(code, loop, m.start(), loops):
            continue
        close = _wt_close(code, m.end() - 1)
        ms = _wt_sleep_ms(code, m.group(1), _wt_split_args(code[m.end():close]))
        total += ms or 0.0
    return total


def _wt_loop_ceiling(code: str, loop: dict, loops: list[dict], helpers: set[str]) -> float | None:
    """Total sleep of one iteration (all branches) or None if not bounded."""
    body = code[loop["start"]:loop["end"]]
    if any(loop["start"] < lp["start"] < loop["end"] and _WT_SLEEP.search(code, lp["start"], lp["end"]) for lp in loops):
        return None
    total = 0.0
    spans = []
    for m in _WT_SLEEP.finditer(code, loop["start"], loop["end"]):
        close = _wt_close(code, m.end() - 1)
        ms = _wt_sleep_ms(code, m.group(1), _wt_split_args(code[m.end():close]))
        if ms is None:
            return None
        total += ms
        spans.append((m.start(), close))
    rest = "".join(ch for i, ch in enumerate(body, loop["start"]) if not any(a <= i <= b for a, b in spans))
    if re.search(r"\bK_(?:MSEC|SECONDS|USEC|MINUTES|HOURS|FOREVER|TICKS)\b|\bSYS_TIMEOUT_MS\b", rest):
        return None
    if any(re.search(rf"\b{re.escape(h)}\s*\(", rest) for h in helpers):
        return None
    return total


def _wt_guards(code: str, loop: dict, pos: int) -> list[tuple[str, str]]:
    """(condition, guarded text) of each if around pos inside loop."""
    guards = []
    for brace in _wt_open_blocks(code, loop["start"], pos):
        head = _wt_stmt_prefix(code, loop["start"], brace)
        m = re.search(r"\bif\s*\(", head)
        if m:
            hs = brace - len(head) + m.end() - 1
            cond = code[hs + 1:_wt_close(code, hs)]
            guards.append((cond, code[brace:_wt_close(code, brace)]))
    prefix = _wt_stmt_prefix(code, loop["start"], pos)
    m = re.search(r"\bif\s*\(", prefix)
    if m:
        hs = pos - len(prefix) + m.end() - 1
        stmt_end = code.find(";", pos)
        guards.append((code[hs + 1:_wt_close(code, hs)], code[pos:stmt_end + 1]))
    return guards


def _wt_counter_once(code: str, loop: dict, loops: list[dict], var: str) -> bool:
    """var is advanced by exactly one on every iteration of loop."""
    v = re.escape(var)
    bump = rf"(?:\+\+\s*{v}\b|\b{v}\s*\+\+|\b{v}\s*\+=\s*1\b|\b{v}\s*=\s*{v}\s*\+\s*1\b)"
    in_header = len(re.findall(bump, loop["header"].split(";")[-1])) if loop["kw"] == "for" else 0
    body = [loop["start"] + m.start() for m in re.finditer(bump, code[loop["start"]:loop["end"]])]
    if in_header + len(body) != 1:
        return False
    if in_header:
        return True
    pos = body[0]
    if any(lp is not loop and loop["start"] < lp["start"] < pos <= lp["end"] for lp in loops):
        return False
    if _wt_open_blocks(code, loop["start"], pos):
        return False
    prefix = _wt_stmt_prefix(code, loop["start"], pos)
    return not _WT_CONTROL.search(prefix) or bool(re.match(r"\s*if\s*\(", prefix))


def _wt_guard_period(code: str, loop: dict, loops: list[dict], cond: str, block: str, floor: float) -> float:
    """Lower bound (ms) on the spacing a rate guard imposes, 0 if none."""
    best = 0.0
    num = r"(\w+|\([^()]*\))"
    for m in re.finditer(
        rf"(?:\+\+\s*)?\(?\s*(\w+)\s*(?:\+\+)?\s*%\s*{num}\s*\)?\s*==\s*0\b"
        rf"|\b0\s*==\s*\(?\s*(\w+)\s*%\s*{num}"
        rf"|!\s*\(\s*(?:\+\+\s*)?(\w+)\s*(?:\+\+)?\s*%\s*{num}\s*\)",
        cond,
    ):
        var = m.group(1) or m.group(3) or m.group(5)
        n = _wt_int(code, m.group(2) or m.group(4) or m.group(6))
        if n and n > 0 and _wt_counter_once(code, loop, loops, var):
            best = max(best, n * floor)
    for m in re.finditer(r"\(?\s*(\w+(?:\s*\(\s*\))?)\s*-\s*(\w+)\s*\)?\s*(>=|>)\s*([^&|?;]+)", cond):
        p = _wt_int(code, m.group(4).strip().rstrip(")"))
        if p and re.search(rf"\b{re.escape(m.group(2))}\s*\+?=", block):
            best = max(best, float(p))
    for m in re.finditer(r"\b(\w+(?:\s*\(\s*\))?)\s*(>=|>|<=|<)\s*(\w+(?:\s*\(\s*\))?)", cond):
        nxt = m.group(3) if m.group(2).startswith(">") else m.group(1)
        if not re.fullmatch(r"[A-Za-z_]\w*", nxt):
            continue
        n = re.escape(nxt)
        a = re.search(rf"\b{n}\s*\+=\s*([^;]+);", block) or re.search(
            rf"\b{n}\s*=\s*[\w()\s]+?\+\s*([^;]+);", block
        )
        if a:
            p = _wt_int(code, a.group(1))
            if p:
                best = max(best, float(p))
    return best


def _wt_timeouts(code: str, funcs) -> list[int | None]:
    """Every watchdog channel timeout (ms) the code installs."""
    exprs: list[tuple[str, int]] = []
    for m in re.finditer(r"\bwindow\s*\.\s*max\s*=\s*([^,;}\n]+)", code):
        exprs.append((m.group(1).strip(), m.start()))
    for m in re.finditer(r"\.\s*window\s*=\s*(?:\(\s*struct\s+\w+\s*\)\s*)?\{", code):
        brace = m.end() - 1
        inner = code[brace + 1:_wt_close(code, brace)]
        mm = re.search(r"\.\s*max\s*=\s*([^,}\n]+)", inner)
        if mm:
            exprs.append((mm.group(1).strip(), m.start()))
        elif not re.search(r"\.\s*\w+\s*=", inner):
            parts = _wt_split_args(inner)
            if len(parts) >= 2:
                exprs.append((parts[1], m.start()))
    for pos, args in _wt_calls(code, "task_wdt_add"):
        if args:
            exprs.append((args[0], pos))
    values: list[int | None] = []
    for expr, pos in exprs:
        func = next((f for f in funcs if f[2] < pos < f[3]), None)
        if func and re.fullmatch(r"[A-Za-z_]\w*", expr) and expr in func[1]:
            k = func[1].index(expr)
            for _p, args in _wt_calls(code, func[0]):
                values.append(_wt_int(code, args[k]) if k < len(args) else None)
            continue
        values.append(_wt_int(code, expr))
    return values


def _wt_feed_calls(code: str, api: str):
    """(loops, [(loop, offset, callee, args)]) for every looped call reaching api.

    None when a timer/work/IRQ callback reaches the feed (its period is not
    modelled here). ``code`` must already be blanked.
    """
    funcs = _wt_functions(code)
    reach = {api}
    for _ in range(3):
        for name, _params, start, end in funcs:
            if name != "main" and any(re.search(rf"\b{re.escape(r)}\s*\(", code[start:end]) for r in reach):
                reach.add(name)
    for m in re.finditer(rf"\b(?:{_WT_CALLBACK_APIS})\s*\(", code):
        args = code[m.end():_wt_close(code, m.end() - 1)]
        if any(re.search(rf"\b{re.escape(r)}\b", args) for r in reach):
            return None
    loops = _wt_loops(code)
    calls = []
    for name in reach:
        for pos, args in _wt_calls(code, name):
            loop = _wt_innermost_loop(loops, pos)
            if loop is not None:
                calls.append((loop, pos, name, args))
    return loops, calls


def wdt_feed_sites(generated_code: str, api: str = "wdt_feed", chan_arg: int = 1):
    """(period lower bound ms, channel expr or None) per looped feed site.

    None when a callback reaches the feed (see _wt_feed_calls).
    """
    code = _wt_blank(generated_code)
    found = _wt_feed_calls(code, api)
    if found is None:
        return None
    loops, calls = found
    sites = []
    for loop, pos, name, args in calls:
        floor = _wt_loop_floor(code, loop, loops)
        lb = floor
        for cond, block in _wt_guards(code, loop, pos):
            lb = max(lb, _wt_guard_period(code, loop, loops, cond, block, floor))
        chan = None
        if name == api and len(args) > chan_arg:
            chan = re.sub(r"\s+", "", args[chan_arg])
        sites.append((lb, chan))
    return sites


def wdt_timing_relation(generated_code: str, api: str = "wdt_feed", chan_arg: int = 1) -> tuple[bool, str]:
    """Is every channel fed faster than its timeout? (False only when provably not.)"""
    code = _wt_blank(generated_code)
    timeouts = _wt_timeouts(code, _wt_functions(code))
    known = [t for t in timeouts if t is not None and t > 0]
    sites = wdt_feed_sites(generated_code, api, chan_arg)
    if sites is None:
        return True, "feed driven by a callback; period not modelled"
    if not sites or not known:
        return True, f"not determinable (feed sites {sites}, timeouts {timeouts})"
    fastest = min(lb for lb, _c in sites)
    if fastest >= min(known):
        return False, (
            f"every looped feed waits >= {fastest:g} ms between feeds, "
            f"but the shortest timeout is {min(known)} ms"
        )
    chans = [c for _lb, c in sites]
    if (
        len(known) == len(timeouts) >= 2
        and None not in chans
        and len(set(chans)) == len(chans) == len(timeouts)
        and not any("[" in c for c in chans)
    ):
        pairs = list(zip(sorted(lb for lb, _c in sites), sorted(known)))
        bad = [(lb, t) for lb, t in pairs if lb >= t]
        if bad:
            return False, (
                f"channels fed every >= {[lb for lb, _ in pairs]} ms cannot all beat "
                f"timeouts {sorted(known)} ms"
            )
    return True, f"feed period floors {sorted(lb for lb, _ in sites)} ms < timeouts {sorted(known)} ms"


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate dual-channel watchdog behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: install_timeout before setup (correct ordering)
    install_pos = find_in_code(generated_code, "wdt_install_timeout")
    setup_pos = find_in_code(generated_code, "wdt_setup")
    order_ok = install_pos != -1 and setup_pos != -1 and install_pos < setup_pos
    # Task watchdog: task_wdt_init() comes first, and the first task_wdt_add()
    # then installs and starts the hardware WDT in that order internally.
    order_ok = order_ok or ordered_in_call_flow(
        generated_code, ["task_wdt_init"], ["task_wdt_add"]
    )
    details.append(
        CheckDetail(
            check_name="install_before_setup",
            passed=order_ok,
            expected="wdt_install_timeout() called before wdt_setup()",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Two different timeout windows (distinct .max values)
    # AI failure: using same timeout for both channels
    # Accept both literal digits and macro identifiers (resolve via #define)
    max_values = _channel_timeouts(generated_code)
    task_timeouts = _task_wdt_timeouts(generated_code)
    # nRF52840's WDT (the prompt's target board) has a single reload value:
    # its driver rejects a second channel with a different window.max. Two
    # hardware channels sharing one window then have different timeouts only
    # if software enforces the other deadline (see _software_deadline).
    shared_window = (
        len(max_values) == 1
        and api_called_repeatedly(generated_code, "wdt_install_timeout")
        and _software_deadline(generated_code)
    )
    has_distinct_timeouts = (
        len(max_values) >= 2 or len(task_timeouts) >= 2 or shared_window
    )
    details.append(
        CheckDetail(
            check_name="distinct_channel_timeouts",
            passed=has_distinct_timeouts,
            expected="At least 2 distinct .max timeout values for different channels",
            actual=(
                f"window.max values: {sorted(map(str, max_values))}; "
                f"task_wdt_add timeouts: {sorted(map(str, task_timeouts))}; "
                f"shared window + software deadline: {shared_window}"
            ),
            check_type="exact_match",
        )
    )

    # Check 3: Both channel IDs used in wdt_feed (not just one)
    # AI failure: feeding only one channel. Counted as distinct channel
    # arguments along the call flow, so one feed helper called with each
    # channel ID counts twice and two feeds of the same ID count once.
    fed_channels = _fed_channels(generated_code)
    feeds_both = len(fed_channels) >= 2
    details.append(
        CheckDetail(
            check_name="feeds_both_channels",
            passed=feeds_both,
            expected="wdt_feed() reached for both channels (two distinct channel IDs)",
            actual=f"channel arguments fed: {sorted(fed_channels)}",
            check_type="constraint",
        )
    )

    # Check 4: Channel IDs from install stored separately (two separate variables)
    # Check for two separate assignments from wdt_install_timeout
    install_assignments = _channel_id_targets(generated_code)
    has_distinct_ids = len(install_assignments) >= 2
    details.append(
        CheckDetail(
            check_name="channel_ids_stored_separately",
            passed=has_distinct_ids,
            expected="Two distinct variables store the channel IDs",
            actual=(
                f"distinct targets: {sorted(install_assignments)}"
                if install_assignments
                else "no assignments found"
            ),
            check_type="constraint",
        )
    )

    # Check 5: WDT_FLAG_RESET_SOC used for both channels
    # Accept either: flag appears >= 2 times, or flag appears once + struct reuse
    # (wdt_install_timeout called >= 2 times with shared config)
    clean = _noise_free(generated_code)
    reset_flag_count = len(re.findall(r"\bWDT_FLAG_RESET_SOC\b", clean))
    installs_repeat = api_called_repeatedly(generated_code, "wdt_install_timeout")
    has_reset_flags = (
        reset_flag_count >= 2
        or (reset_flag_count >= 1 and installs_repeat)
        or _task_wdt_channels_reset(generated_code)
    )
    details.append(
        CheckDetail(
            check_name="reset_flag_on_both_channels",
            passed=has_reset_flags,
            expected="WDT_FLAG_RESET_SOC used on both channel configurations",
            actual=f"{reset_flag_count} WDT_FLAG_RESET_SOC, installs repeated={installs_repeat}",
            check_type="constraint",
        )
    )

    # Check 5b: each channel is fed with its own ID. Feeding channel 0 from
    # the "channel 1" path leaves channel 1 unserviced and lets a stalled
    # fast task be masked by the slow one.
    fed = _fed_channels(generated_code)
    details.append(
        CheckDetail(
            check_name="each_channel_fed_with_own_id",
            passed=len(fed) >= 2,
            expected="wdt_feed() is called with two different channel IDs",
            actual=f"channel arguments fed: {sorted(fed)}",
            check_type="constraint",
        )
    )

    # Check 5c: no channel is installed without a reset action
    # (requirement 3: each channel resets the system if its task stalls).
    no_reset = re.search(
        r"\bWDT_FLAG_RESET_NONE\b|\.flags\s*=\s*0\s*[,}]", clean
    )
    details.append(
        CheckDetail(
            check_name="no_channel_without_reset",
            passed=no_reset is None,
            expected="no channel installed with WDT_FLAG_RESET_NONE / flags 0",
            actual="all channels reset" if no_reset is None else no_reset.group(0),
            check_type="constraint",
        )
    )

    # Check 6: device_is_ready check present
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() check before WDT operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Feed period vs timeout, compared as resolved values (#defines, consts,
    # K_MSEC/K_SECONDS/k_msleep, install-helper arguments): a watchdog fed no
    # faster than it times out resets the board in normal operation.
    timing_ok, timing_why = wdt_timing_relation(generated_code)
    details.append(CheckDetail(
        check_name="each_channel_fed_within_timeout",
        passed=timing_ok,
        expected="each channel is fed more often than its own timeout (window.max)",
        actual=timing_why,
        check_type="constraint",
    ))

    return details
