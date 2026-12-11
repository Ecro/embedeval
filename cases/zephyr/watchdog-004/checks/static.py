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
    install_sites = len(re.findall(r"\bwdt_install_timeout\s*\(", _noise_free(generated_code)))
    has_two_installs = api_called_repeatedly(generated_code, "wdt_install_timeout")
    details.append(
        CheckDetail(
            check_name="two_channels_installed",
            passed=has_two_installs,
            expected="wdt_install_timeout() called twice for two channels",
            actual=f"{install_sites} wdt_install_timeout call site(s); repeated={has_two_installs}",
            check_type="exact_match",
        )
    )

    # Check 3: Uses wdt_setup
    has_setup = scoped_contains(generated_code, 'wdt_setup', scope='code_only')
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
