"""Tests for verification levels: classification, scoring, leaderboard, merge."""

from __future__ import annotations

from pathlib import Path

import pytest

from embedeval.cli import _build_comprehensive_results
from embedeval.evaluator import _verification_level_or_none
from embedeval.models import (
    CaseCategory,
    CaseMetadata,
    CaseTier,
    DifficultyTier,
    EvalPlatform,
    EvalResult,
    LayerResult,
    Sdk,
    TokenUsage,
    VerificationLevel,
)
from embedeval.reporter import _verification_breakdown
from embedeval.scorer import score
from embedeval.test_tracker import CaseResult, TrackerData
from embedeval.verification import (
    EXECUTED_SLICE,
    STATIC_SLICE,
    classify_case,
    is_executed,
    is_static,
)

MODEL = "test-model"


def _case(
    root: Path,
    name: str = "demo-001",
    *,
    platform: str = "native_sim",
    sdk: str = "zephyr",
    cmake: bool = True,
    expected_output: bool = False,
    extra: str = "",
) -> Path:
    case = root / sdk / name
    (case / "checks").mkdir(parents=True)
    (case / "metadata.yaml").write_text(
        f"id: {name}\ncategory: timer\ndifficulty: easy\ntitle: t\n"
        f"description: d\ntags: []\nplatform: {platform}\nsdk: {sdk}\n"
        f"estimated_tokens: 1\nsdk_version: '4.1.0'\n{extra}",
        encoding="utf-8",
    )
    if cmake:
        (case / "CMakeLists.txt").write_text("project(demo)\n", encoding="utf-8")
    if expected_output:
        (case / "checks" / "expected_output.txt").write_text("OK\n", encoding="utf-8")
    return case


class TestClassifyCase:
    def test_native_sim_with_expected_output(self, tmp_path: Path) -> None:
        case = _case(tmp_path, expected_output=True)
        assert classify_case(case) is VerificationLevel.EXECUTED_OUTPUT

    def test_native_sim_without_expected_output(self, tmp_path: Path) -> None:
        assert classify_case(_case(tmp_path)) is VerificationLevel.EXECUTED

    def test_no_build_files_is_static(self, tmp_path: Path) -> None:
        assert classify_case(_case(tmp_path, cmake=False)) is VerificationLevel.STATIC

    def test_l1_skip(self, tmp_path: Path) -> None:
        case = _case(tmp_path, extra="l1_skip: true\n", expected_output=True)
        assert classify_case(case) is VerificationLevel.L1_SKIPPED

    def test_l1_skip_without_build_files_is_static(self, tmp_path: Path) -> None:
        """A case with nothing to compile is static whatever l1_skip says."""
        case = _case(tmp_path, cmake=False, extra="l1_skip: true\n")
        assert classify_case(case) is VerificationLevel.STATIC

    def test_l1_skip_wins_over_l2_skip(self, tmp_path: Path) -> None:
        case = _case(tmp_path, extra="l1_skip: true\nl2_skip: true\n")
        assert classify_case(case) is VerificationLevel.L1_SKIPPED

    def test_hardware_board_compiles_only(self, tmp_path: Path) -> None:
        case = _case(
            tmp_path, extra="build_board: nrf52840dk/nrf52840\n", expected_output=True
        )
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_qemu_board_executes(self, tmp_path: Path) -> None:
        case = _case(tmp_path, extra="build_board: qemu_cortex_m3\n")
        assert classify_case(case) is VerificationLevel.EXECUTED

    def test_qemu_board_with_expected_output(self, tmp_path: Path) -> None:
        case = _case(tmp_path, extra="build_board: qemu_x86\n", expected_output=True)
        assert classify_case(case) is VerificationLevel.EXECUTED_OUTPUT

    def test_qemu_board_with_l2_skip_compiles_only(self, tmp_path: Path) -> None:
        case = _case(tmp_path, extra="build_board: qemu_cortex_m3\nl2_skip: true\n")
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_l2_skip_compiles_only(self, tmp_path: Path) -> None:
        case = _case(tmp_path, extra="l2_skip: true\n")
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_esp_idf_runs_under_qemu(self, tmp_path: Path) -> None:
        # ESP-IDF builds in Espressif's image and runs under its QEMU; the
        # case needs no CMakeLists.txt (the evaluator writes the project).
        case = _case(tmp_path, platform="esp_idf", sdk="esp-idf", cmake=False)
        assert classify_case(case) is VerificationLevel.EXECUTED

    def test_esp_idf_with_expected_output(self, tmp_path: Path) -> None:
        case = _case(tmp_path, platform="esp_idf", sdk="esp-idf", expected_output=True)
        assert classify_case(case) is VerificationLevel.EXECUTED_OUTPUT

    def test_esp_idf_l2_skip_compiles_only(self, tmp_path: Path) -> None:
        case = _case(
            tmp_path,
            platform="esp_idf",
            sdk="esp-idf",
            cmake=False,
            expected_output=True,
            extra="l2_skip: true\n",
        )
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_stm32_compiles_only(self, tmp_path: Path) -> None:
        # Built and linked in embedeval-stm32; not run.
        case = _case(tmp_path, platform="stm32_hal", sdk="stm32-hal", cmake=False)
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_stm32_expected_output_still_compile_only(self, tmp_path: Path) -> None:
        case = _case(
            tmp_path, platform="stm32_hal", sdk="freertos", expected_output=True
        )
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_host_board_remap_does_not_change_level(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EMBEDEVAL_NATIVE_SIM_BOARD", "native_sim/native/64")
        case = _case(tmp_path, expected_output=True)
        assert classify_case(case) is VerificationLevel.EXECUTED_OUTPUT

    def test_build_env_does_not_change_level(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The level describes the benchmark image, not the reporting shell."""
        monkeypatch.delenv("EMBEDEVAL_ENABLE_BUILD", raising=False)
        assert classify_case(_case(tmp_path)) is VerificationLevel.EXECUTED

    def test_missing_metadata_defaults_to_native_sim(self, tmp_path: Path) -> None:
        case = tmp_path / "zephyr" / "bare-001"
        (case / "checks").mkdir(parents=True)
        (case / "CMakeLists.txt").write_text("project(x)\n", encoding="utf-8")
        assert classify_case(case) is VerificationLevel.EXECUTED


class TestSliceHelpers:
    def test_executed_levels(self) -> None:
        assert is_executed(VerificationLevel.EXECUTED)
        assert is_executed(VerificationLevel.EXECUTED_OUTPUT)
        assert not is_executed(VerificationLevel.COMPILE_ONLY)

    def test_static_levels(self) -> None:
        assert is_static(VerificationLevel.STATIC)
        assert is_static(VerificationLevel.L1_SKIPPED)
        assert not is_static(VerificationLevel.EXECUTED)

    def test_none_is_neither(self) -> None:
        assert not is_executed(None)
        assert not is_static(None)


def _result(
    case_id: str,
    passed: bool,
    level: VerificationLevel | None,
    *,
    model: str = MODEL,
    attempt: int = 1,
) -> EvalResult:
    return EvalResult(
        case_id=case_id,
        category=CaseCategory.TIMER,
        model=model,
        attempt=attempt,
        generated_code="",
        layers=[
            LayerResult(
                layer=0,
                name="static_analysis",
                passed=passed,
                details=[],
                duration_seconds=0.0,
            )
        ],
        failed_at_layer=None if passed else 0,
        passed=passed,
        duration_seconds=0.0,
        token_usage=TokenUsage(input_tokens=0, output_tokens=0, total_tokens=0),
        cost_usd=0.0,
        verification_level=level,
    )


class TestVerificationScores:
    def test_levels_and_slices(self) -> None:
        results = [
            _result("a", True, VerificationLevel.STATIC),
            _result("b", True, VerificationLevel.L1_SKIPPED),
            _result("c", False, VerificationLevel.EXECUTED),
            _result("d", True, VerificationLevel.EXECUTED_OUTPUT),
            _result("e", True, VerificationLevel.COMPILE_ONLY),
        ]
        by = {vs.level: vs for vs in score(results).verification_scores}
        assert by[STATIC_SLICE].passed_cases == 2
        assert by[STATIC_SLICE].total_cases == 2
        assert by[EXECUTED_SLICE].pass_at_1 == pytest.approx(0.5)
        assert by["compile_only"].total_cases == 1
        # compile-only belongs to neither slice
        assert by[EXECUTED_SLICE].total_cases + by[STATIC_SLICE].total_cases == 4

    def test_attempts_collapse_to_one_case(self) -> None:
        results = [
            _result("a", False, VerificationLevel.EXECUTED, attempt=1),
            _result("a", True, VerificationLevel.EXECUTED, attempt=2),
        ]
        by = {vs.level: vs for vs in score(results).verification_scores}
        assert by["executed"].total_cases == 1
        assert by["executed"].passed_cases == 1

    def test_unrecorded_level_reported_as_unknown(self) -> None:
        by = {
            vs.level: vs for vs in score([_result("a", True, None)]).verification_scores
        }
        assert by["unknown"].total_cases == 1
        assert EXECUTED_SLICE not in by and STATIC_SLICE not in by

    def test_empty_results(self) -> None:
        assert score([]).verification_scores == []

    def test_models_kept_apart(self) -> None:
        results = [
            _result("a", True, VerificationLevel.EXECUTED, model="m1"),
            _result("a", False, VerificationLevel.EXECUTED, model="m2"),
        ]
        by = {vs.level: vs for vs in score(results).verification_scores}
        assert by["executed"].total_cases == 2


class TestLeaderboardSection:
    def test_renders_model_row_with_slices(self) -> None:
        report = score(
            [
                _result("a", True, VerificationLevel.STATIC),
                _result("b", False, VerificationLevel.EXECUTED_OUTPUT),
            ]
        )
        text = "\n".join(_verification_breakdown([report]))
        assert "## Verification Level Breakdown" in text
        assert f"| {MODEL} |" in text
        assert "Executed (D+E+F)" in text and "0.0% (0/1)" in text
        assert "Static (A+B)" in text and "100.0% (1/1)" in text

    def test_absent_levels_are_not_columns(self) -> None:
        report = score([_result("a", True, VerificationLevel.STATIC)])
        text = "\n".join(_verification_breakdown([report]))
        assert "C. Compile only" not in text

    def test_no_section_without_scores(self) -> None:
        assert _verification_breakdown([score([])]) == []


def _meta(case_id: str) -> CaseMetadata:
    return CaseMetadata(
        id=case_id,
        category=CaseCategory.TIMER,
        difficulty=DifficultyTier.EASY,
        title="t",
        description="d",
        tags=[],
        platform=EvalPlatform.NATIVE_SIM,
        sdk=Sdk.ZEPHYR,
        estimated_tokens=1,
        sdk_version="4.1.0",
        tier=CaseTier.CORE,
    )


class TestTrackerMerge:
    def _tracker(self) -> TrackerData:
        tracker = TrackerData()
        tracker.results[MODEL] = {
            "old-001": CaseResult(
                case_id="old-001",
                model=MODEL,
                passed=True,
                failed_at_layer=None,
                failed_checks=[],
                case_git_hash="a" * 16,
                tested_at="2026-04-11T00:00:00+00:00",
            )
        }
        return tracker

    def test_synthesized_result_gets_current_level(self) -> None:
        merged = _build_comprehensive_results(
            [],
            self._tracker(),
            MODEL,
            {"old-001": _meta("old-001")},
            {"old-001": VerificationLevel.L1_SKIPPED},
        )
        assert merged[0].verification_level is VerificationLevel.L1_SKIPPED

    def test_without_levels_stays_none(self) -> None:
        merged = _build_comprehensive_results(
            [], self._tracker(), MODEL, {"old-001": _meta("old-001")}
        )
        assert merged[0].verification_level is None


class TestEvaluatorRecordsLevel:
    def test_level_for_real_case_dir(self, tmp_path: Path) -> None:
        case = _case(tmp_path, expected_output=True)
        assert _verification_level_or_none(case) is VerificationLevel.EXECUTED_OUTPUT

    def test_classification_error_yields_none(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(_case_dir: Path) -> VerificationLevel:
            raise RuntimeError("broken metadata")

        monkeypatch.setattr("embedeval.verification.classify_case", boom)
        assert _verification_level_or_none(tmp_path) is None


class TestCliShowsLevels:
    def test_list_prints_level(self, tmp_path: Path) -> None:
        from typer.testing import CliRunner

        from embedeval.cli import app

        _case(tmp_path, "run-001", expected_output=True)
        result = CliRunner().invoke(app, ["list", "--cases", str(tmp_path)])
        assert result.exit_code == 0, result.output
        assert "executed_output" in result.output

    def test_categories_counts_executed_cases(self, tmp_path: Path) -> None:
        from typer.testing import CliRunner

        from embedeval.cli import app

        _case(tmp_path, "run-001")
        _case(tmp_path, "cfg-001", cmake=False)
        result = CliRunner().invoke(app, ["categories", "--cases", str(tmp_path)])
        assert result.exit_code == 0, result.output
        row = next(
            ln for ln in result.output.splitlines() if ln.strip().startswith("timer")
        )
        assert row.split()[-1] == "1"  # Run column: only run-001 executes
        assert "executed 1" in result.output and "static 1" in result.output

    def test_categories_empty_dir(self, tmp_path: Path) -> None:
        from typer.testing import CliRunner

        from embedeval.cli import app

        result = CliRunner().invoke(app, ["categories", "--cases", str(tmp_path)])
        assert result.exit_code == 0
        assert "No cases found" in result.output


class TestLeaderboardCommand:
    def _tracker_with(self, results_dir: Path, case_id: str, passed: bool) -> None:
        from embedeval.test_tracker import save_tracker

        tracker = TrackerData()
        tracker.results[MODEL] = {
            case_id: CaseResult(
                case_id=case_id,
                model=MODEL,
                passed=passed,
                failed_at_layer=None if passed else 2,
                failed_checks=[],
                case_git_hash="a" * 16,
                tested_at="2026-12-07T00:00:00+00:00",
            )
        }
        save_tracker(tracker, results_dir)

    def test_rebuilds_with_verification_section(self, tmp_path: Path) -> None:
        from typer.testing import CliRunner

        from embedeval.cli import app

        cases = tmp_path / "cases"
        _case(cases, "run-001", expected_output=True)
        results = tmp_path / "results"
        results.mkdir()
        self._tracker_with(results, "run-001", passed=False)
        out = CliRunner().invoke(
            app, ["leaderboard", "--cases", str(cases), "--results", str(results)]
        )
        assert out.exit_code == 0, out.output
        text = (results / "LEADERBOARD.md").read_text()
        assert "## Verification Level Breakdown" in text
        assert "0.0% (0/1)" in text
        assert "## Category Results" in text  # Hiloop parse contract intact

    def test_empty_tracker_fails(self, tmp_path: Path) -> None:
        from typer.testing import CliRunner

        from embedeval.cli import app

        out = CliRunner().invoke(
            app, ["leaderboard", "--cases", str(tmp_path), "--results", str(tmp_path)]
        )
        assert out.exit_code == 1
        assert not (tmp_path / "LEADERBOARD.md").exists()

    def test_tracker_cases_all_gone_fails(self, tmp_path: Path) -> None:
        from typer.testing import CliRunner

        from embedeval.cli import app

        cases = tmp_path / "cases"
        _case(cases, "other-001")
        results = tmp_path / "results"
        results.mkdir()
        self._tracker_with(results, "deleted-001", passed=True)
        out = CliRunner().invoke(
            app, ["leaderboard", "--cases", str(cases), "--results", str(results)]
        )
        assert out.exit_code == 1
        assert "No tracked model" in out.output
