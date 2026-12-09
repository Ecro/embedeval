"""Behavioral checks for dual-channel watchdog application."""

import re

from embedeval.models import CheckDetail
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
    """wdt_install_timeout plus every helper that (transitively) calls it."""
    bodies = function_bodies(_noise_free(code))
    names = {"wdt_install_timeout"}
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



def _fed_channels(code: str, depth: int = 2) -> set[str]:
    """Distinct channel expressions passed to ``wdt_feed`` along the flow.

    A feed inside a helper whose channel argument is one of its parameters
    resolves to the arguments at that helper's call sites (up to ``depth``
    levels). An array slot indexed by a variable (``ids[i]`` in a loop)
    counts as two channels.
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
                elif re.search(r"\[[A-Za-z_]\w*\]", expr):
                    out |= {expr + "#0", expr + "#1"}
                else:
                    out.add(expr)
        return out

    return resolve("wdt_feed", 1, depth)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate dual-channel watchdog behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: install_timeout before setup (correct ordering)
    install_pos = find_in_code(generated_code, "wdt_install_timeout")
    setup_pos = find_in_code(generated_code, "wdt_setup")
    order_ok = install_pos != -1 and setup_pos != -1 and install_pos < setup_pos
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
    has_distinct_timeouts = len(max_values) >= 2
    details.append(
        CheckDetail(
            check_name="distinct_channel_timeouts",
            passed=has_distinct_timeouts,
            expected="At least 2 distinct .max timeout values for different channels",
            actual=f"found {len(max_values)} distinct value(s): {sorted(map(str, max_values))}",
            check_type="exact_match",
        )
    )

    # Check 3: Both channel IDs used in wdt_feed (not just one)
    # AI failure: feeding only one channel
    feed_count = generated_code.count("wdt_feed")
    feeds_both = feed_count >= 2
    details.append(
        CheckDetail(
            check_name="feeds_both_channels",
            passed=feeds_both,
            expected="wdt_feed() called for both channels (at least 2 calls)",
            actual=f"{feed_count} wdt_feed calls found",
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

    return details
