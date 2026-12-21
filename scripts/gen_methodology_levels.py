# ruff: noqa: E501  (the doc paragraphs are kept as single lines, as in METHODOLOGY.md)
"""Regenerate the verification-level text and table in docs/METHODOLOGY.md.

Counts come from case metadata through ``embedeval.verification.classify_case``
(public cases only), so the doc matches what L1/L2 actually do. Run from the
repository root after changing ``build_board``, ``l1_skip``/``l2_skip``,
``kconfig_check`` or build files:

    uv run python scripts/gen_methodology_levels.py
"""

import collections
import re
from pathlib import Path

import yaml

from embedeval.runner import iter_case_dirs
from embedeval.verification import classify_case

ORDER = [
    "static",
    "l1_skipped",
    "compile_only",
    "executed",
    "executed_output",
    "executed_tests",
]
rows = collections.defaultdict(collections.Counter)
boards = collections.defaultdict(collections.Counter)
tot = collections.Counter()
for d in iter_case_dirs(Path("cases")):
    m = yaml.safe_load((d / "metadata.yaml").read_text())
    lv = classify_case(d).value
    rows[m["category"]][lv] += 1
    tot[lv] += 1
    if (d / "CMakeLists.txt").is_file() and m.get("sdk") == "zephyr":
        boards[m["category"]][(m.get("build_board") or "native_sim").split("/")[0]] += 1
n = sum(tot.values())


def cell(c, k):
    return str(c[k]) if c[k] else "·"


table = [
    "| Category | Cases | Static (A) | l1_skip (B) | Compile only (C) | Run (D) | Run + output (E) | Run + hidden tests (F) | Zephyr boards |",
    "|----------|------:|-----------:|------------:|-----------------:|--------:|-----------------:|-----------------------:|---------------|",
]
for cat in sorted(rows):
    c = rows[cat]
    b = (
        ", ".join(
            f"{k} {v}" for k, v in sorted(boards[cat].items(), key=lambda x: -x[1])
        )
        or "—"
    )
    table.append(
        f"| {cat} | {sum(c.values())} | "
        + " | ".join(cell(c, k) for k in ORDER)
        + f" | {b} |"
    )
table.append(
    f"| **Total** | **{n}** | " + " | ".join(f"**{tot[k]}**" for k in ORDER) + " | |"
)

scope = f"""**Board target selection:** Each Zephyr case declares `build_board` in metadata.yaml (default: `native_sim`); a fragment case's board is its `kconfig_check`/`devicetree_check` board. That board is appended to the LLM prompt (`Target board: {{board}}`). Non-Zephyr cases get no board line (until 2026-12 every case got one, defaulting to `native_sim`, which contradicted Linux, ESP-IDF and STM32 HAL prompts). L1 compiles every Zephyr case that ships a `CMakeLists.txt` for its board, hardware boards included. L2 executes only boards that run without hardware: `native_sim` and QEMU boards (`qemu_*`, using the QEMU binaries in the Zephyr SDK of the benchmark image). See `scripts/verify_references_build.py` for reference solution build validation.

**L1/L2 scope (verification levels):** How much of a case's grading actually executes is recorded per case as a verification level (`src/embedeval/verification.py`), reported per model in the leaderboard's *Verification Level Breakdown* and per case by `embedeval list` / `embedeval categories`. Of the {n} public cases: {tot["static"]} are graded statically only (A: Yocto recipes, U-Boot, RAUC and similar text graded by regex; ESP-IDF and STM32 HAL build in Docker since 2026-12-10, embedded Linux since 2026-12-22), {tot["l1_skipped"]} still carry `l1_skip` because their reference does not build (B), {tot["compile_only"]} are built or configured but not run (C: hardware board, `l2_skip`, a Kconfig fragment or devicetree overlay checked against a real board, or an embedded-Linux build), {tot["executed"]} run with only a clean exit checked (D), {tot["executed_output"]} run with stdout checked against `checks/expected_output.txt` (E), and {tot["executed_tests"]} run a hidden Ztest suite against an interface the prompt names (F). A case is promoted to D/E only when the reference's main path actually executes in the emulated environment; where the emulator sends it straight to an error path (no BT controller, no network interface, no SPI target, a counter-based watchdog that rejects `WDT_OPT_PAUSE_HALTED_BY_DBG`), it stays compile-only.\n\n**Kconfig fragments (`kconfig_check`):** Kconfig and MCUboot cases output a `.conf` fragment. Since 2026-12, L1 configures a stub application with the fragment (`west build --cmake-only`, plus MCUboot itself when `kconfig_check.mcuboot` is set) on the case's `kconfig_check.board` and fails it on any symbol Zephyr's Kconfig rejects: undefined in every tree, not user-configurable, a choice member that lost, malformed text, or an assignment that did not take because a dependency is off. Dependencies that only a board or devicetree can provide (`DT_HAS_*`, `HAS_*`, `SOC_*`…) are exempt. See `src/embedeval/kconfig_check.py`.\n\n**Devicetree overlays (`devicetree_check`):** Device-tree cases output an `.overlay`. Since 2026-12, L1 configures a stub application with it on the case's `devicetree_check.board` and fails it on any `devicetree error`: a syntax error, an undefined label or phandle, a duplicate label, or a node that breaks its binding (undeclared property, wrong cell count, missing required property, `pinctrl-names` not matching the `pinctrl-N` states). Whether the description is *true* for the hardware (pins, DMA request lines, which clock is enabled) is left to the L3 checks. See `src/embedeval/devicetree_check.py`.\n\n**Hidden tests (`checks/ztest/`):** Since 2026-12, a case can grade runtime behaviour with a Ztest suite the model never sees. The prompt names an interface (functions with exact signatures, a global the tests read, or a hook the code must call); the suite is linked into the submission's own firmware, with the submission's `main()` renamed `embedeval_app_main()` because Ztest supplies `main` (a test that needs `main()`'s setup starts it in a thread). L2 passes only if every hidden suite reports success before the timeout; a missing or mis-declared interface fails to build, at L1. Each suite ships seeded bugs (`checks/ztest_negatives.py`) that `scripts/verify_hidden_tests.py` proves the suite catches, and the reference must pass. This replaces stdout keyword matching, which graded wording rather than behaviour. See `src/embedeval/ztest_harness.py`."""

runtime = """**Runtime implication:** Cases with `build_board: native_sim` (or none) or a `qemu_*` board execute L2 unless `l2_skip` is set. Hardware boards (nrf52840dk) auto-skip L2 with a pass, which the verification level records as compile-only."""

legend = """**Legend:** counts per verification level (see `src/embedeval/verification.py`). "Zephyr boards" counts the build targets of Zephyr cases that ship build files. Regenerate this table from case metadata rather than editing it by hand."""

p = Path("docs/METHODOLOGY.md")
s = p.read_text()
s = re.sub(
    r"\*\*Board target selection:\*\*.*?\n\n\*\*L1/L2 scope \(verification levels\):\*\*.*?\n(?:\n\*\*Kconfig fragments.*?\n)?(?:\n\*\*Devicetree overlays.*?\n)?(?:\n\*\*Hidden tests.*?\n)?",
    lambda m: scope + "\n",
    s,
    count=1,
    flags=re.S,
)
s = re.sub(
    r"\*\*Runtime implication:\*\*.*?\n",
    lambda m: runtime + "\n",
    s,
    count=1,
    flags=re.S,
)
s = re.sub(
    r"(Verification level per category \(public cases\):\n\n)\| Category.*?\n\n\*\*Legend:\*\*.*?\n",
    lambda m: (
        "Verification level per category (public cases):\n\n"
        + "\n".join(table)
        + "\n\n"
        + legend
        + "\n"
    ),
    s,
    count=1,
    flags=re.S,
)
p.write_text(s)
print(dict(tot), n)
