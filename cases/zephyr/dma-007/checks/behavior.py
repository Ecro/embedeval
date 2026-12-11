"""Behavioral checks for DMA channel priority configuration."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import resolve_define
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import api_called_repeatedly, blank_comments, function_bodies

_SIGNATURE = re.compile(
    r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^;{]*?)\)\s*\{", re.MULTILINE | re.DOTALL
)


def _split_args(text: str) -> list[str]:
    """Split an argument list on commas outside nested brackets."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts]


def _const_value(code: str, expr: str) -> int | None:
    """Integer value of a literal or a #define name (parentheses stripped)."""
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    expr = re.sub(r"(?<=[0-9a-fA-F])[uUlL]+$", "", expr)
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", expr):
        return int(expr, 16)
    if expr.isdigit():
        return int(expr)
    if re.fullmatch(r"\w+", expr):
        return resolve_define(code, expr)
    return None


def _priority_values(code: str) -> list[int]:
    """Every value ``channel_priority`` can be assigned.

    Literals and #define names resolve directly. When the right-hand side is a
    parameter of a per-channel setup helper (``cfg->channel_priority =
    priority``), the argument passed at each call site of that helper is used.
    """
    text = strip_string_literals(strip_comments(code))
    values: list[int] = []
    for match in re.finditer(r"channel_priority\s*=\s*([^;,}\n]+)", text):
        expr = match.group(1).strip()
        value = _const_value(code, expr)
        if value is not None:
            values.append(value)
            continue
        member = re.fullmatch(r"\w+(?:\s*(?:\.|->)\s*\w+)*\s*(?:\.|->)\s*(\w+)", expr)
        if member:
            values.extend(_member_values(code, text, member.group(1)))
            continue
        if not re.fullmatch(r"\w+", expr):
            continue
        for sig in _SIGNATURE.finditer(text):
            open_brace = sig.end() - 1
            depth, end = 0, open_brace
            for end in range(open_brace, len(text)):
                depth += {"{": 1, "}": -1}.get(text[end], 0)
                if depth == 0:
                    break
            if not open_brace < match.start() < end:
                continue
            params = [re.findall(r"\w+", p)[-1:] for p in _split_args(sig.group(2))]
            if [expr] not in params:
                break
            index = params.index([expr])
            for call in re.finditer(rf"\b{re.escape(sig.group(1))}\s*\(", text):
                if call.start() == sig.start(1):
                    continue
                depth, pos = 1, call.end()
                while pos < len(text) and depth:
                    depth += {"(": 1, ")": -1}.get(text[pos], 0)
                    pos += 1
                args = _split_args(text[call.end() : pos - 1])
                if index < len(args):
                    arg_value = _const_value(code, args[index])
                    if arg_value is not None:
                        values.append(arg_value)
            break
    return values


def _member_values(code: str, text: str, member: str) -> list[int]:
    """Constant values stored in struct member ``member`` anywhere in ``text``.

    Follows ``cfg.channel_priority = ctx->priority`` to the per-channel
    context's designated initialisers (``.priority = HIGH_PRIORITY``) and
    plain member assignments (``ctx_low.priority = 7``).
    """
    values = []
    store = rf"(?:\.|->)\s*{re.escape(member)}\s*=(?!=)\s*([^;,}}\n]+)"
    for match in re.finditer(store, text):
        value = _const_value(code, match.group(1))
        if value is not None:
            values.append(value)
    return values


# ---------------------------------------------------------------------------
# Safety checks (2026-12-09): validated configs, separate signals, both
# channels awaited and verified.
# ---------------------------------------------------------------------------

_CONFIG_APIS = ("dma_config", "dma_configure")
_GIVE_APIS = ("k_sem_give", "k_event_post", "k_event_set", "k_poll_signal_raise",
              "k_condvar_signal", "k_condvar_broadcast", "k_msgq_put", "k_fifo_put",
              "atomic_set", "atomic_inc", "atomic_or", "atomic_set_bit")
_WAIT_APIS = ("k_sem_take", "k_event_wait", "k_event_wait_all", "k_poll",
              "k_condvar_wait", "k_msgq_get", "k_fifo_get", "k_queue_get")


def _noise_free(code: str) -> str:
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code
    )


def _paren_end(text: str, open_paren: int) -> int:
    depth = 0
    for i in range(open_paren, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i + 1
    return len(text)


def _result_tested(body: str, call_start: int) -> bool:
    """The value of the call at ``call_start`` is tested before it is lost."""
    stmt_start = max(body.rfind(";", 0, call_start), body.rfind("{", 0, call_start),
                     body.rfind("}", 0, call_start)) + 1
    prefix = body[stmt_start:call_start]
    if re.search(r"\b(?:if|while|return)\b|[!?&|<>]|==", prefix):
        return True
    m = re.search(r"([A-Za-z_]\w*)\s*(\|=|\+=|=)\s*(?:\([^()]*\)\s*)?$", prefix)
    if not m:
        return False
    var = m.group(1)
    end = _paren_end(body, body.find("(", call_start))
    rest = body[end:]
    reassign = re.search(rf"(?<![\w.>]){re.escape(var)}\s*=(?!=)", rest)
    window = rest[: reassign.start()] if reassign else rest
    return bool(re.search(
        rf"\b(?:if|while)\s*\([^;{{]*\b{re.escape(var)}\b"
        rf"|\breturn\s+[^;]*\b{re.escape(var)}\b"
        rf"|\b{re.escape(var)}\s*(?:<|>|==|!=)"
        rf"|[!?]\s*{re.escape(var)}\b",
        window,
    ))


def configs_validated(code: str) -> bool:
    """Every channel configuration's result is tested.

    A dma_config() inside a helper must be tested there, and when the helper
    returns a value, every call of the helper must test that value too.
    """
    clean = _noise_free(code)
    bodies = dict(function_bodies(clean))
    sites = 0
    for name, body in bodies.items():
        for m in re.finditer(r"\b(?:%s)\s*\(" % "|".join(_CONFIG_APIS), body):
            sites += 1
            if not _result_tested(body, m.start()):
                return False
            if name == "main":
                continue
            sig = re.search(rf"^[^\n;{{}}]*\b(void)\s+{re.escape(name)}\s*\(", clean, re.MULTILINE)
            if sig:
                continue  # void helper: tested and handled inside
            for other, obody in bodies.items():
                for c in re.finditer(rf"\b{re.escape(name)}\s*\(", obody):
                    if other != name and not _result_tested(obody, c.start()):
                        return False
    return sites > 0


def _callbacks(clean: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\bdma_callback\s*=\s*&?\s*(\w+)", clean)))


def separate_completion_signals(code: str) -> bool:
    """The two channels' completions do not land on one shared signal.

    Targets are the objects the callbacks signal. A target taken from
    user_data or a struct reached through a parameter is per-channel by
    construction and accepted; a callback that branches on the channel and
    signals two objects is accepted too. Fails only when every completion
    provably signals the same single object.
    """
    clean = _noise_free(code)
    bodies = dict(function_bodies(clean))
    targets: set[str] = set()
    for cb in _callbacks(clean):
        body = bodies.get(cb)
        if body is None:
            return True
        params = re.search(rf"\b{re.escape(cb)}\s*\(([^)]*)\)\s*\{{", clean)
        param_names = set(re.findall(r"(\w+)\s*(?:,|$)", params.group(1))) if params else set()
        locals_from_params = set(re.findall(
            r"(\w+)\s*=(?!=)[^;]*\b(?:%s)\b" % "|".join(param_names),
            body)) if param_names else set()
        for m in re.finditer(r"\b(%s)\s*\(" % "|".join(_GIVE_APIS), body):
            args = body[m.end():_paren_end(body, m.end() - 1) - 1]
            first = args.split(",")[0].strip().lstrip("&").strip()
            root = re.match(r"\w+", first)
            if not root:
                return True
            if root.group(0) in param_names | locals_from_params:
                return True  # per-channel object reached through user_data
            extra = ",".join(a.strip() for a in args.split(",")[1:2]) if m.group(1).startswith(
                ("k_event", "atomic_or", "atomic_set_bit")) else ""
            if set(re.findall(r"\w+", extra)) & (param_names | locals_from_params):
                return True  # e.g. k_event_post(&ev, BIT(channel))
            targets.add(re.sub(r"\s+", "", first) + "|" + extra)
    return len(targets) != 1


def waits_for_both(code: str) -> bool:
    """The thread waits for both completions, not only one."""
    clean = _noise_free(code)
    if re.search(r"\bk_event_wait_all\s*\(|\bk_poll\s*\(", clean):
        return True
    if re.search(r"\bk_event_wait\s*\([^;]*\|", clean):
        return True
    return any(api_called_repeatedly(code, api) for api in _WAIT_APIS)


def _compare_loops(text: str) -> int:
    """Loops whose body compares array elements (byte-by-byte verify)."""
    count = 0
    for m in re.finditer(r"\b(?:for|while)\s*\(", text):
        start = _paren_end(text, m.end() - 1)
        seg = text[start:].lstrip()
        if seg.startswith("{"):
            depth, end = 0, 0
            for k, ch in enumerate(seg):
                depth += {"{": 1, "}": -1}.get(ch, 0)
                if depth == 0:
                    end = k
                    break
            seg = seg[: end + 1]
        else:
            seg = seg.split(";")[0]
        if re.search(r"\]\s*(?:!=|==)|(?:!=|==)\s*[\w.>-]+\s*\[", seg):
            count += 1
    return count


def verifies_both(code: str) -> bool:
    """Both destinations are compared: two compares, or one that runs per channel."""
    if api_called_repeatedly(code, "memcmp"):
        return True
    clean = _noise_free(code)
    bodies = dict(function_bodies(clean))
    total = len(re.findall(r"\bmemcmp\s*\(", clean)) + _compare_loops(clean)
    if total >= 2:
        return True
    for name, body in bodies.items():
        if name != "main" and (re.search(r"\bmemcmp\s*\(", body) or _compare_loops(body)):
            if api_called_repeatedly(code, name):
                return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA channel priority behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Different priority values used (not same for both channels)
    priority_matches = _priority_values(generated_code)
    different_priorities = len(set(priority_matches)) >= 2
    details.append(
        CheckDetail(
            check_name="different_priority_values",
            passed=different_priorities,
            expected="Two channels configured with different priority values",
            actual=f"priorities found: {priority_matches}" if priority_matches else "priority values not found",
            check_type="constraint",
        )
    )

    # Check 2: Both channels configured before either is started
    # All dma_config calls should appear before dma_start calls
    last_config_pos = generated_code.rfind("dma_config(")
    first_start_pos = find_in_code(generated_code, "dma_start(")
    configs_before_starts = (
        last_config_pos != -1
        and first_start_pos != -1
        and last_config_pos < first_start_pos
    )
    details.append(
        CheckDetail(
            check_name="both_channels_configured_before_start",
            passed=configs_before_starts,
            expected="All dma_config() calls before any dma_start() call",
            actual="correct order" if configs_before_starts else "wrong order — configure both before starting",
            check_type="constraint",
        )
    )

    # Check 3: Completion synchronization for both channels: a completion wait
    # that runs for each channel -- two wait call sites, a wait inside a loop,
    # a per-transfer wait helper called twice, or a wait-for-all (k_poll,
    # k_event_wait_all). Spelling count alone failed a k_sem_take in a helper.
    has_dual_sync = waits_for_both(generated_code)
    details.append(
        CheckDetail(
            check_name="completion_sync_for_both_channels",
            passed=has_dual_sync,
            expected="Synchronization mechanism for both channel completions",
            actual="waits for both" if has_dual_sync else "one completion wait only",
            check_type="constraint",
        )
    )

    # Check 4: Verification of both destination buffers
    has_verify = generated_code.count("memcmp") >= 1 or (
        scoped_contains(generated_code, 'OK', scope='code_only') and scoped_contains(generated_code, 'DMA', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="both_buffers_verified",
            passed=has_verify,
            expected="DMA output verified (memcmp or success message)",
            actual="present" if has_verify else "missing verification",
            check_type="constraint",
        )
    )

    # Check 5: device_is_ready check
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_is_ready_check",
            passed=has_ready,
            expected="device_is_ready() called before DMA operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    validated = configs_validated(generated_code)
    details.append(CheckDetail(
        check_name="both_configs_validated",
        passed=validated,
        expected="the result of every channel's dma_config() is checked before starting",
        actual="checked" if validated else "a dma_config() result is ignored",
        check_type="constraint",
    ))

    separate = separate_completion_signals(generated_code)
    details.append(CheckDetail(
        check_name="separate_completion_signals",
        passed=separate,
        expected="each channel's completion signals its own object (semaphore, event bit, flag)",
        actual="separate" if separate else "both completions signal the same object",
        check_type="constraint",
    ))

    both_waited = waits_for_both(generated_code)
    details.append(CheckDetail(
        check_name="waits_for_both_channels",
        passed=both_waited,
        expected="the thread waits for both channels' completion signals",
        actual="both" if both_waited else "only one completion is awaited",
        check_type="constraint",
    ))

    both_verified = verifies_both(generated_code)
    details.append(CheckDetail(
        check_name="verifies_both_destinations",
        passed=both_verified,
        expected="both destination buffers compared with their sources",
        actual="both" if both_verified else "only one destination is compared",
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
