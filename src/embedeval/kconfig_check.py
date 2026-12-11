"""Verify a Kconfig fragment against the real Zephyr (and MCUboot) Kconfig trees.

Kconfig/boot cases ask for a ``.conf`` fragment. Until 2026-12 they were graded
by regex alone, and a regex can only compare the fragment with the reference —
so a reference that used a symbol Zephyr does not have (``CONFIG_SPI_DMA``,
``CONFIG_BT_COEX``, nRF Connect SDK–only ``CONFIG_SECURE_BOOT``) rewarded every
model that repeated it. Configuring a stub application with the fragment makes
Zephyr's own Kconfig the judge.

What fails a fragment, per assigned symbol:

* **undefined** — the symbol exists in none of the configured trees (Zephyr
  aborts the build on these: ``Aborting due to Kconfig warnings``);
* **not user-configurable** — assigning a symbol that has no prompt;
* **unmet dependency** — assigned ``y``/a value but Kconfig resolved it to
  something else because a dependency is off. Dependencies on board or
  devicetree capability (``DT_HAS_*``, ``HAS_*``, ``SOC_*``…) are exempt: a
  fragment cannot provide hardware, and the stub board is an arbitrary choice;
* **choice overridden** — a choice member set ``y`` lost to another member;
* **malformed line** — text in the fragment that is not an assignment or
  comment.

Each symbol is judged in the tree(s) that define it: the application tree,
and the MCUboot tree when the case enables it. A symbol both define (``FLASH``,
``UPDATEABLE_IMAGE_NUMBER``) is valid if it takes its value in either. A fragment that
mixes application and bootloader options (``CONFIG_BOOTLOADER_MCUBOOT`` with
``CONFIG_BOOT_SIGNATURE_TYPE_RSA``) therefore passes as long as every symbol is
valid where it lives; where to put each line is the prompt's concern.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_KCONFIG_BOARD = "nrf52840dk/nrf52840"
MCUBOOT_APP_DIR = "/opt/zephyrproject/bootloader/mcuboot/boot/zephyr"

# Dependencies a fragment cannot satisfy: they describe the board/devicetree.
_ENV_DEP_PREFIXES = ("DT_HAS_", "HAS_", "SOC_", "BOARD_", "ARCH_", "CPU_")

_ASSIGN_RE = re.compile(r"^\s*CONFIG_(\w+)\s*=")
_UNDEFINED_RE = re.compile(
    r"warning: attempt to assign the value .*? to the undefined symbol (\w+)"
)
_UNMET_RE = re.compile(
    r"warning: (\w+) \(defined at [^)]*\) was assigned the value '([^']*)' but got"
    r" the value '([^']*)'\. Check these unsatisfied dependencies: (.*?)\. See ",
    re.DOTALL,
)
_NOT_CONFIGURABLE_RE = re.compile(
    r"(?:error|warning): (\w+) \(defined at [^)]*\) is assigned in a configuration"
    r" file, but is not directly user-configurable",
    re.DOTALL,
)
_CHOICE_RE = re.compile(
    r"warning: The choice symbol (\w+) \(defined at [^)]*\) was selected \(set =y\),"
    r" but (\w+|no symbol) ended up as the choice selection",
    re.DOTALL,
)
_MALFORMED_RE = re.compile(r"warning: ignoring malformed line '([^']*)'")
_DEP_SYMBOL_RE = re.compile(r"\b([A-Z][A-Z0-9_]*)\s*\(=")
# Kconfig ran at all (otherwise the configure died before judging anything).
KCONFIG_RAN_MARKER = "Parsing "


@dataclass
class KconfigDiagnostics:
    """What one configure run said about the fragment."""

    ran: bool = False
    undefined: set[str] = field(default_factory=set)
    unmet: dict[str, str] = field(default_factory=dict)  # symbol -> deps text
    not_configurable: set[str] = field(default_factory=set)
    choice_overridden: dict[str, str] = field(default_factory=dict)
    malformed: list[str] = field(default_factory=list)


def _unwrap(log: str) -> str:
    """Join Kconfig's hard-wrapped warning lines into single lines."""
    return re.sub(r"\n(?!warning:|error:|-- |CMake |Parsing |\S+:\d+: )", " ", log)


def parse_diagnostics(log: str) -> KconfigDiagnostics:
    """Extract Kconfig verdicts from a ``west build --cmake-only`` log."""
    text = _unwrap(log)
    diag = KconfigDiagnostics(ran=KCONFIG_RAN_MARKER in log)
    diag.undefined = set(_UNDEFINED_RE.findall(text))
    for sym, _wanted, _got, deps in _UNMET_RE.findall(text):
        diag.unmet[sym] = " ".join(deps.split())
    diag.not_configurable = set(_NOT_CONFIGURABLE_RE.findall(text))
    for sym, winner in _CHOICE_RE.findall(text):
        diag.choice_overridden[sym] = winner
    diag.malformed = _MALFORMED_RE.findall(text)
    return diag


def assigned_symbols(fragment: str) -> list[str]:
    """Symbols the fragment assigns, in order, without the ``CONFIG_`` prefix."""
    out: list[str] = []
    for line in fragment.splitlines():
        m = _ASSIGN_RE.match(line)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def is_environment_dependency(
    deps: str,
    enabled: set[str] | None = None,
    env_blocked: set[str] | None = None,
) -> bool:
    """True if what is left unsatisfied describes the board/devicetree.

    ``deps`` is Kconfig's "unsatisfied dependencies" expression. Symbols the
    fragment itself sets ``y`` (``enabled``) are the fragment's share of the
    expression; if every other symbol in it is a board/devicetree capability,
    only hardware is missing. ``SPI_NOR`` depends on
    ``DT_HAS_JEDEC_SPI_NOR_ENABLED && FLASH``: with ``CONFIG_FLASH=y`` in the
    fragment, the missing piece is a devicetree node, not a Kconfig line.

    ``env_blocked`` are enabled symbols that are themselves off only for
    board reasons. A dependency on them alone is a hardware gap one step
    removed: ``CDC_ACM_SERIAL_INITIALIZE_AT_BOOT`` depends on
    ``USBD_CDC_ACM_CLASS``, which is off where the board has no
    ``zephyr,cdc-acm-uart`` node.
    """
    enabled = enabled or set()
    env_blocked = env_blocked or set()
    named = list(dict.fromkeys(_DEP_SYMBOL_RE.findall(deps)))
    named += [
        s for s in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", deps) if s not in named
    ]
    symbols = [s for s in named if s not in enabled]
    if not symbols:
        # Only the fragment's own symbols are named. If one of them is off for
        # board reasons, that is why; otherwise the fragment conflicts with
        # itself (e.g. ``!FOO`` while setting FOO=y) — never exempt.
        own = [s for s in named if s in enabled]
        return bool(own) and all(s in env_blocked for s in own)
    return all(s.startswith(_ENV_DEP_PREFIXES) for s in symbols)


def _env_blocked(tree: KconfigDiagnostics, enabled: set[str]) -> set[str]:
    """Enabled symbols left off only by the board, followed through chains."""
    blocked: set[str] = set()
    while True:
        more = {
            s
            for s in enabled & set(tree.unmet)
            if s not in blocked
            and is_environment_dependency(tree.unmet[s], enabled, blocked)
        }
        if not more:
            return blocked
        blocked |= more


def _enabled_symbols(fragment: str) -> set[str]:
    return {
        m.group(1)
        for line in fragment.splitlines()
        if (m := re.match(r"^\s*CONFIG_(\w+)\s*=\s*y\s*$", line))
    }


def _symbol_problems(
    sym: str, tree: KconfigDiagnostics, enabled: set[str]
) -> list[str]:
    out: list[str] = []
    if sym in tree.not_configurable:
        out.append(f"CONFIG_{sym}: not user-configurable (no prompt)")
    blocked = _env_blocked(tree, enabled)
    if sym in tree.unmet and not is_environment_dependency(
        tree.unmet[sym], enabled, blocked
    ):
        out.append(f"CONFIG_{sym}: unmet dependency {tree.unmet[sym]}")
    if sym in tree.choice_overridden:
        out.append(f"CONFIG_{sym}: choice overridden by {tree.choice_overridden[sym]}")
    return out


def judge(
    fragment: str,
    app: KconfigDiagnostics,
    mcuboot: KconfigDiagnostics | None = None,
) -> list[str]:
    """Return one problem per defect; an empty list means the fragment is valid."""
    problems: list[str] = []
    for line in app.malformed:
        problems.append(f"malformed line: {line.strip()[:80]}")

    enabled = _enabled_symbols(fragment)
    trees = [app] if mcuboot is None else [app, mcuboot]
    for sym in assigned_symbols(fragment):
        homes = [t for t in trees if sym not in t.undefined]
        if not homes:
            where = "Zephyr or MCUboot" if mcuboot is not None else "Zephyr"
            problems.append(f"CONFIG_{sym}: undefined in {where}")
            continue
        # A symbol both trees define (FLASH, UPDATEABLE_IMAGE_NUMBER) is valid
        # if it takes its value in either; report the application tree's view.
        verdicts = [_symbol_problems(sym, t, enabled) for t in homes]
        if all(verdicts):
            problems.extend(verdicts[0])
    return problems
