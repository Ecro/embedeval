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

    # Check 5: wdt_feed called at least twice (for two channels)
    feed_count = generated_code.count("wdt_feed")
    has_two_feeds = feed_count >= 2
    details.append(
        CheckDetail(
            check_name="both_channels_fed",
            passed=has_two_feeds,
            expected="wdt_feed() called for both channels",
            actual=f"{feed_count} wdt_feed calls found",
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
