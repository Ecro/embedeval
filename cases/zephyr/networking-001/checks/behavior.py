"""Behavioral checks for MQTT client."""

import re

from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, has_error_check
from embedeval.check_utils import scoped_contains


# --- safety rules (seeded-bug audit 2026-12) ---
# Result-flow helpers: where an API's return value is tested and what the
# branches that test it do. Comments and string literals are blanked first.


def _fl_blank(code: str) -> str:
    def _b(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = blank_comments(code)
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', _b, code)
    return re.sub(r"'(?:[^'\\\n]|\\.)+'", _b, code)

def _fl_stmt_start(code: str, pos: int) -> int:
    return max(code.rfind(ch, 0, pos) for ch in ";{}") + 1

def _fl_close(code: str, open_idx: int, pair: str = "()") -> int:
    depth = 0
    for i in range(open_idx, len(code)):
        if code[i] == pair[0]:
            depth += 1
        elif code[i] == pair[1]:
            depth -= 1
            if depth == 0:
                return i
    return len(code) - 1

def _fl_stmt(code: str, pos: int) -> tuple[int, int]:
    """Span of the statement starting at ``pos`` (a block, an if, or `...;`)."""
    i = pos
    while i < len(code) and code[i].isspace():
        i += 1
    if i < len(code) and code[i] == "{":
        return i, _fl_close(code, i, "{}") + 1
    m = re.match(r"(?:if|while|for|switch)\s*\(", code[i:])
    if m:
        cl = _fl_close(code, i + m.end() - 1)
        _s, end = _fl_stmt(code, cl + 1)
        if code[i:i + 2] == "if":
            el = re.match(r"\s*else\b", code[end:])
            if el:
                _s, end = _fl_stmt(code, end + el.end())
        return i, end
    end = code.find(";", i)
    return i, (len(code) if end == -1 else end + 1)

_FL_SIG = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", re.MULTILINE | re.DOTALL)

def _fl_functions(b: str) -> list[tuple[str, int, int]]:
    out = []
    for m in _FL_SIG.finditer(b):
        if m.group(1) in ("if", "while", "for", "switch"):
            continue
        ob = m.end() - 1
        out.append((m.group(1), ob, _fl_close(b, ob, "{}")))
    return out

def _fl_enclosing(funcs: list[tuple[str, int, int]], pos: int) -> tuple[str, int, int] | None:
    for f in funcs:
        if f[1] < pos <= f[2]:
            return f
    return None

def _fl_sites(b: str, name: str) -> list[int]:
    sites = []
    for m in re.finditer(rf"\b{re.escape(name)}\s*\(", b):
        prev = re.search(r"(\w+|\S)\s*$", b[: m.start()])
        tok = prev.group(1) if prev else ""
        if tok == "*" or (re.fullmatch(r"\w+", tok) and tok not in ("return", "else", "do", "case")):
            continue  # definition / prototype
        sites.append(m.start())
    return sites

def _fl_cond(b: str, pos: int) -> dict | None:
    """If ``pos`` sits inside an if/while/switch condition, describe it."""
    st = _fl_stmt_start(b, pos)
    heads = list(re.finditer(r"\b(if|while|switch)\s*\(", b[st:pos]))
    if not heads:
        return None
    op = st + heads[-1].end() - 1
    cl = _fl_close(b, op)
    if cl < pos:
        return None
    t0, t1 = _fl_stmt(b, cl + 1)
    rec = {"kind": heads[-1].group(1), "cond": b[op:cl + 1], "then": (t0, t1), "else": None}
    el = re.match(r"\s*else\b", b[t1:]) if rec["kind"] == "if" else None
    if el:
        rec["else"] = _fl_stmt(b, t1 + el.end())
    return rec

def _fl_uses(code: str, func: str) -> list[tuple[int, list]]:
    """Per call site of ``func``: how its result is used.

    Each use is ('cond', record) or ('return', enclosing-function-name).
    """
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    result = []
    for site in _fl_sites(b, func):
        uses: list = []
        enc = _fl_enclosing(funcs, site)
        fn_end = enc[2] if enc else len(b)
        rec = _fl_cond(b, site)
        lead = b[_fl_stmt_start(b, site):site]
        if rec:
            uses.append(("cond", rec))
        if not rec and re.search(r"\breturn\s*(?:\(\s*\w+\s*\)\s*)?$", lead):
            uses.append(("return", enc[0] if enc else None))
        else:
            # `x = f()` (also inside a condition: `while ((n = recv()) > 0)`)
            a = re.search(r"\b(\w+)\s*=\s*(?:\(\s*[\w\s\*]+\)\s*)?$", lead)
            if a:
                var = a.group(1)
                start = b.find(";", site)
                for occ in re.finditer(rf"\b{re.escape(var)}\b", b[:fn_end]):
                    if occ.start() <= start:
                        continue
                    if re.match(r"\s*=[^=]", b[occ.end():]):
                        break  # reassigned before any test
                    r2 = _fl_cond(b, occ.start())
                    if r2:
                        uses.append(("cond", r2))
                        continue
                    if re.search(r"\breturn\b", b[_fl_stmt_start(b, occ.start()):occ.start()]):
                        uses.append(("return", enc[0] if enc else None))
                        break
        result.append((site, uses))
    return result

def _fl_site_checked(code: str, uses: list, depth: int) -> bool:
    for kind, info in uses:
        if kind == "cond":
            return True
        if kind == "return":
            if not info or info == "main" or not _fl_sites(_fl_blank(code), info):
                return True  # main / callback: the caller is the runtime
            if depth > 0 and _fl_checked(code, info, depth - 1):
                return True
    return False

def _fl_checked(code: str, func: str, depth: int = 2) -> bool:
    """Some call of ``func`` has its result tested (or propagated to a test)."""
    return any(_fl_site_checked(code, u, depth) for _s, u in _fl_uses(code, func))

_FL_EXIT = re.compile(r"\b(?:return|goto|break|exit|_exit|abort|k_panic|k_oops)\b")

def _fl_error_exits(code: str, func: str, depth: int = 2, extra: tuple = ()) -> bool:
    """Some test of ``func``'s result has a branch that leaves (return/goto/break)."""
    b = _fl_blank(code)
    pat = _FL_EXIT if not extra else re.compile(
        _FL_EXIT.pattern[:-3] + "|" + "|".join(map(re.escape, extra)) + r")\b"
    )
    for _site, uses in _fl_uses(code, func):
        for kind, info in uses:
            if kind == "cond":
                for span in (info["then"], info["else"]):
                    if span and pat.search(b[span[0]:span[1]]):
                        return True
            elif kind == "return":
                if not info or info == "main" or not _fl_sites(b, info):
                    return True
                if depth > 0 and _fl_error_exits(code, info, depth - 1, extra):
                    return True
    return False


def _mqtt_evt_branch(b: str, evt: str) -> str:
    """Code that handles ``evt`` in the event callback (switch case or if)."""
    m = re.search(rf"\bcase\s+{evt}\s*:", b)
    if m:
        nxt = re.search(r"\bcase\s+\w+\s*:|\bdefault\s*:", b[m.end():])
        return b[m.end(): m.end() + nxt.start()] if nxt else b[m.end():]
    for m in re.finditer(rf"\b{evt}\b", b):
        rec = _fl_cond(b, m.start())
        if rec:
            return b[rec["then"][0]:rec["then"][1]]
    return ""


_MQTT_SET = (
    r"\b(\w+)\s*=\s*(?!false\b|0\b)[^;=][^;]*;"
    r"|\batomic_set\s*\(\s*&?\s*(\w+)\s*,\s*(?:true|1)\s*\)"
    r"|\batomic_set_bit\s*\(\s*&?\s*(\w+)"
)
_MQTT_CLEAR = (
    r"\b(\w+)\s*=\s*(?:false|0)\s*;"
    r"|\batomic_set\s*\(\s*&?\s*(\w+)\s*,\s*(?:false|0)\s*\)"
    r"|\batomic_clear(?:_bit)?\s*\(\s*&?\s*(\w+)"
)


def _mqtt_vars(seg: str, pat: str) -> set[str]:
    return {g for m in re.finditer(pat, seg) for g in m.groups() if g}


def _publish_gated(code: str, flags: set[str]) -> bool:
    """A test of the connected flag precedes the (path to the) publish call."""
    if not flags:
        return False
    b = _fl_blank(code)
    funcs = _fl_functions(b)
    reach = {"mqtt_publish"}
    grew = True
    while grew:
        grew = False
        for name, ob, cb in funcs:
            if name not in reach and any(
                re.search(rf"\b{re.escape(t)}\s*\(", b[ob:cb]) for t in reach
            ):
                reach.add(name)
                grew = True
    flag_re = re.compile(r"\b(?:" + "|".join(map(re.escape, flags)) + r")\b")
    for name, ob, cb in funcs:
        body = b[ob:cb]
        for t in reach - {name}:
            for m in re.finditer(rf"\b{re.escape(t)}\s*\(", body):
                for h in re.finditer(r"\b(?:if|while)\s*\(", body[: m.start()]):
                    if flag_re.search(body[h.end(): _fl_close(body, h.end() - 1)]):
                        return True
                # a helper handed the flag's address waits on it: wait_for(&connected, ...)
                for h in re.finditer(r"\b\w+\s*\([^;]*&\s*(\w+)", body[: m.start()]):
                    if flag_re.fullmatch(h.group(1)):
                        return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate MQTT behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Both connect and publish present
    # (ordering enforced by program logic — connect in main, publish after)
    has_connect = scoped_contains(generated_code, 'mqtt_connect', scope='code_only')
    has_publish = scoped_contains(generated_code, 'mqtt_publish', scope='code_only')
    details.append(
        CheckDetail(
            check_name="connect_and_publish_present",
            passed=has_connect and has_publish,
            expected="Both mqtt_connect() and mqtt_publish() present",
            actual=f"connect={has_connect}, publish={has_publish}",
            check_type="constraint",
        )
    )

    # Check 2: Event handler covers CONNACK
    has_connack = scoped_contains(generated_code, 'MQTT_EVT_CONNACK', scope='code_only')
    details.append(
        CheckDetail(
            check_name="handles_connack",
            passed=has_connack,
            expected="MQTT_EVT_CONNACK handled in event callback",
            actual="present" if has_connack else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: mqtt_input/mqtt_live in loop
    # (LLM failure: not calling mqtt_input for protocol processing)
    has_input = scoped_contains(generated_code, 'mqtt_input', scope='code_only')
    has_live = scoped_contains(generated_code, 'mqtt_live', scope='code_only')
    details.append(
        CheckDetail(
            check_name="protocol_loop",
            passed=has_input and has_live,
            expected="mqtt_input() and mqtt_live() in main loop",
            actual=f"input={has_input}, live={has_live}",
            check_type="constraint",
        )
    )

    # Check 4: Topic string defined (not empty)
    has_topic = (
        "topic" in generated_code.lower()
        and (scoped_contains(generated_code, '"test/', scope='code_only') or scoped_contains(generated_code, 'topic', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="topic_defined",
            passed=has_topic,
            expected="MQTT topic string defined",
            actual="present" if has_topic else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Error handling on connect
    has_conn_err = has_error_check(generated_code)
    details.append(
        CheckDetail(
            check_name="connect_error_handling",
            passed=has_conn_err,
            expected="Error check on mqtt_connect return (< 0, != 0, == 0, etc.)",
            actual="present" if has_conn_err else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Client ID set
    has_client_id = scoped_contains(generated_code, 'client_id', scope='code_only')
    details.append(
        CheckDetail(
            check_name="client_id_set",
            passed=has_client_id,
            expected="MQTT client_id configured",
            actual="present" if has_client_id else "missing",
            check_type="exact_match",
        )
    )

    # Check 7: Port number in network byte order (htons)
    # Zephyr's own byte-order helpers (sys_cpu_to_be16, net_htons, zsock_htons)
    # are the same conversion as htons(); a call in code (not a comment) counts.
    has_htons = bool(re.search(
        r'\b(?:htons|net_htons|zsock_htons|sys_cpu_to_be16)\s*\(',
        blank_comments(generated_code),
    ))
    details.append(
        CheckDetail(
            check_name="port_byte_order",
            passed=has_htons,
            expected="htons() used for port number (network byte order)",
            actual="htons found" if has_htons else "no htons for port",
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

    # --- safety rules (seeded-bug audit 2026-12) ---
    def _add(name: str, ok: bool, expected: str) -> None:
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=expected,
                actual="ok" if ok else "violated",
                check_type="constraint",
            )
        )

    b_ = _fl_blank(generated_code)
    set_flags = _mqtt_vars(_mqtt_evt_branch(b_, "MQTT_EVT_CONNACK"), _MQTT_SET)
    clear_flags = _mqtt_vars(_mqtt_evt_branch(b_, "MQTT_EVT_DISCONNECT"), _MQTT_CLEAR)
    _add("connack_sets_connected_flag", bool(set_flags),
         "MQTT_EVT_CONNACK handler sets a connected flag")
    _add("disconnect_clears_connected_flag", bool(set_flags & clear_flags),
         "MQTT_EVT_DISCONNECT handler clears the flag CONNACK sets")
    _add("publish_gated_on_connected_flag", _publish_gated(generated_code, set_flags),
         "mqtt_publish() only reached after testing the connected flag")
    _add("mqtt_connect_result_checked", _fl_checked(generated_code, "mqtt_connect"),
         "mqtt_connect() return value tested")
    _add("mqtt_publish_result_checked", _fl_checked(generated_code, "mqtt_publish"),
         "mqtt_publish() return value tested (directly or via the helper that returns it)")
    _add("mqtt_input_error_stops_loop",
         _fl_error_exits(generated_code, "mqtt_input", extra=("mqtt_abort", "mqtt_disconnect")),
         "an mqtt_input() error leaves the loop (break/return/goto) or tears the connection down")

    return details
