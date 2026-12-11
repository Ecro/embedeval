"""Static analysis checks for dual-channel watchdog application."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    api_called_repeatedly,
    function_bodies,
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



# Same rule as behavior.py's feeds_both_channels (kept in step by hand).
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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate dual-channel watchdog code structure and required elements."""
    details: list[CheckDetail] = []

    # Check 1: Includes watchdog header
    has_wdt_h = scoped_contains(generated_code, 'zephyr/drivers/watchdog.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="watchdog_header_included",
            passed=has_wdt_h,
            expected="zephyr/drivers/watchdog.h included",
            actual="present" if has_wdt_h else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: Calls wdt_install_timeout twice (two channels)
    # Counted along the call flow: one wdt_install_timeout() inside a helper
    # that main calls twice (or inside a loop) installs two channels.
    # Zephyr's task watchdog (task_wdt_add per channel, over the hardware
    # WDT) is accepted too: nRF52840's WDT has one reload value for all
    # channels, so it is how two channels get two different timeouts there.
    install_sites = len(
        re.findall(
            r"\b(?:wdt_install_timeout|task_wdt_add)\s*\(", _noise_free(generated_code)
        )
    )
    has_two_installs = api_called_repeatedly(
        generated_code, "wdt_install_timeout"
    ) or api_called_repeatedly(generated_code, "task_wdt_add")
    details.append(
        CheckDetail(
            check_name="two_channels_installed",
            passed=has_two_installs,
            expected="wdt_install_timeout() called twice for two channels",
            actual=f"{install_sites} install call site(s); repeated={has_two_installs}",
            check_type="exact_match",
        )
    )

    # Check 3: Uses wdt_setup
    # task_wdt_init() installs and starts the hardware WDT (wdt_setup) itself.
    has_setup = bool(
        re.search(r"\b(?:wdt_setup|task_wdt_init)\s*\(", _noise_free(generated_code))
    )
    details.append(
        CheckDetail(
            check_name="wdt_setup_called",
            passed=has_setup,
            expected="wdt_setup() called",
            actual="present" if has_setup else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: Two separate channel ID variables (AI failure: using same ID for both)
    # Two distinct variables (or loop-filled array slots) receive the IDs
    # returned by wdt_install_timeout() or by a helper that wraps it.
    id_targets = _channel_id_targets(generated_code)
    has_two_ids = len(id_targets) >= 2
    details.append(
        CheckDetail(
            check_name="separate_channel_ids",
            passed=has_two_ids,
            expected="Separate channel IDs stored for each watchdog channel",
            actual=f"ID targets: {sorted(id_targets)}",
            check_type="constraint",
        )
    )

    # Check 5: wdt_feed reached for two distinct channels: one feed helper
    # called with each channel ID counts twice, feeding one ID twice once.
    fed_channels = _fed_channels(generated_code)
    has_two_feeds = len(fed_channels) >= 2
    details.append(
        CheckDetail(
            check_name="both_channels_fed",
            passed=has_two_feeds,
            expected="wdt_feed() called for both channels",
            actual=f"channel arguments fed: {sorted(fed_channels)}",
            check_type="constraint",
        )
    )

    # Check 6: device_is_ready check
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

    return details
