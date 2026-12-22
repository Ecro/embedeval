"""Classify how much of a case's grading actually executes.

L1 (compile) and L2 (runtime) auto-pass whenever they cannot run: no build
files, an SDK the benchmark image cannot build, an ``l1_skip`` reference, a
hardware board, ``l2_skip``. A raw pass@1 therefore mixes cases proven by
compiling and running with cases graded by regex alone, and reports "not
verified" as "passed".

The 2026-12 coverage audit measured the cost: 68% of the 267 cases were
graded without compiling or running anything, and the same model (Opus 5)
scored 77-91% on those but 36% on cases whose runtime output is checked —
category rankings tracked verification depth more than capability.

:func:`classify_case` reproduces the evaluator's own skip decisions, so a
case's level always matches what L1/L2 do for it. The level describes the
standard benchmark environment (the ``embedeval-zephyr`` Docker image, and
Espressif's ESP-IDF image and ``embedeval-stm32`` for ESP-IDF and STM32
cases): it is
a property of the case, not of the shell that happens to generate a report,
so leaderboards built without ``EMBEDEVAL_ENABLE_BUILD`` classify identically.
"""

from __future__ import annotations

from pathlib import Path

from embedeval.models import (
    EXECUTED_LEVELS,
    STATIC_LEVELS,
    VerificationLevel,
)
from embedeval.ztest_harness import has_hidden_tests

# Slice labels used alongside the per-level scores.
EXECUTED_SLICE = "executed_slice"
STATIC_SLICE = "static_slice"


def classify_case(case_dir: Path) -> VerificationLevel:
    """Return the deepest layer that genuinely runs for ``case_dir``.

    Follows the evaluator's skip decisions:
    1. STM32 HAL cases compile and link in ``embedeval-stm32``; they are
       not run -> COMPILE_ONLY.
       ESP-IDF cases build in Espressif's image (``esp_idf``): ``l2_skip``
       -> COMPILE_ONLY; else they run under QEMU -> EXECUTED_OUTPUT with
       ``checks/expected_output.txt``, otherwise EXECUTED.
    2. ``kconfig_check`` / ``devicetree_check`` (fragment configured against
       the real Kconfig tree or board devicetree) -> COMPILE_ONLY, unless
       ``l1_skip`` -> L1_SKIPPED.
       ``linux_check`` (built or verified in ``embedeval-linux``, not run)
       -> COMPILE_ONLY.
       Otherwise, no ``CMakeLists.txt`` (Yocto, U-Boot, RAUC...) -> STATIC.
       Checked before ``l1_skip``: a case with no build files could never
       compile, so an ``l1_skip`` flag on it changes nothing (the evaluator
       auto-passes either way) and "static" is the accurate description.
    3. ``l1_skip`` -> L1_SKIPPED.
    4. Hardware ``build_board`` or ``l2_skip`` -> COMPILE_ONLY.
    5. native_sim or a ``qemu_*`` board with a hidden Ztest suite
       (``checks/ztest/*.c``) -> EXECUTED_TESTS; else with
       ``checks/expected_output.txt`` -> EXECUTED_OUTPUT; else EXECUTED.
    """
    from embedeval.evaluator import (
        _is_esp_idf_case,
        _is_fragment_case,
        _is_l1_skipped,
        _is_l2_skipped,
        _is_runnable_board,
        _is_stm32_case,
        _linux_spec,
        _load_case_meta,
    )

    if _is_stm32_case(case_dir):
        return VerificationLevel.COMPILE_ONLY
    if _is_esp_idf_case(case_dir):
        if _is_l2_skipped(case_dir):
            return VerificationLevel.COMPILE_ONLY
        if (case_dir / "checks" / "expected_output.txt").is_file():
            return VerificationLevel.EXECUTED_OUTPUT
        return VerificationLevel.EXECUTED
    if _is_fragment_case(case_dir):
        if _is_l1_skipped(case_dir):
            return VerificationLevel.L1_SKIPPED
        return VerificationLevel.COMPILE_ONLY
    if _linux_spec(case_dir) is not None:
        return VerificationLevel.COMPILE_ONLY
    if not (case_dir / "CMakeLists.txt").is_file():
        return VerificationLevel.STATIC
    if _is_l1_skipped(case_dir):
        return VerificationLevel.L1_SKIPPED

    meta = _load_case_meta(case_dir)
    # Classify on the declared board, not the host remap: the remapped
    # native_sim/native/64 still executes, and a report must not depend on
    # EMBEDEVAL_NATIVE_SIM_BOARD.
    board = (meta.build_board if meta is not None else None) or "native_sim"
    if not _is_runnable_board(board) or _is_l2_skipped(case_dir):
        return VerificationLevel.COMPILE_ONLY
    if has_hidden_tests(case_dir):
        return VerificationLevel.EXECUTED_TESTS
    if (case_dir / "checks" / "expected_output.txt").is_file():
        return VerificationLevel.EXECUTED_OUTPUT
    return VerificationLevel.EXECUTED


def is_executed(level: VerificationLevel | None) -> bool:
    """True when the firmware was actually run (exit code or output checked)."""
    return level in EXECUTED_LEVELS


def is_static(level: VerificationLevel | None) -> bool:
    """True when neither compile nor run verified the case."""
    return level in STATIC_LEVELS
