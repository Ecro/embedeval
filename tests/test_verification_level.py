"""Tests for verification-level tracking and the per-level pass@1 breakdown.

Layers that cannot run are recorded as passes, so a ``passed`` verdict means
different things depending on what really executed. These tests pin how the
level is derived from case + environment, how it survives the tracker round
trip, and how it is aggregated and reported.
"""

from pathlib import Path

import pytest
import yaml

from embedeval.cli import _build_comprehensive_results, _parse_verification
from embedeval.evaluator import evaluate, planned_verification_level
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
from embedeval.reporter import _verification_breakdown, generate_leaderboard
from embedeval.scorer import score
from embedeval.test_tracker import TrackerData, update_tracker

V = VerificationLevel


def _case(
    tmp_path: Path,
    name: str = "case-001",
    *,
    cmake: bool = True,
    expected_output: bool = False,
    **meta_overrides: object,
) -> Path:
    case_dir = tmp_path / name
    (case_dir / "checks").mkdir(parents=True)
    meta: dict[str, object] = {
        "id": name,
        "category": "timer",
        "difficulty": "easy",
        "title": "t",
        "description": "d",
        "tags": [],
        "platform": "native_sim",
        "sdk": "zephyr",
        "estimated_tokens": 100,
        "sdk_version": "4.1.0",
    }
    meta.update(meta_overrides)
    (case_dir / "metadata.yaml").write_text(yaml.dump(meta), encoding="utf-8")
    if cmake:
        (case_dir / "CMakeLists.txt").write_text("project(x)\n", encoding="utf-8")
    if expected_output:
        (case_dir / "checks" / "expected_output.txt").write_text(
            "Counter value:\n", encoding="utf-8"
        )
    return case_dir


@pytest.fixture()
def build_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDEVAL_ENABLE_BUILD", "docker")
    monkeypatch.delenv("IDF_PATH", raising=False)
    monkeypatch.delenv("STM32_HAL_PATH", raising=False)
    monkeypatch.delenv("EMBEDEVAL_NATIVE_SIM_BOARD", raising=False)


class TestPlannedVerificationLevel:
    def test_native_sim_with_expected_output_is_runtime_output(
        self, tmp_path: Path, build_docker: None
    ) -> None:
        case = _case(tmp_path, expected_output=True)
        assert planned_verification_level(case) == V.RUNTIME_OUTPUT

    def test_native_sim_without_expected_output_is_runtime(
        self, tmp_path: Path, build_docker: None
    ) -> None:
        assert planned_verification_level(_case(tmp_path)) == V.RUNTIME

    def test_qualified_native_sim_board_still_executes(
        self,
        tmp_path: Path,
        build_docker: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # aarch64 hosts remap the board; it must not be read as hardware.
        monkeypatch.setenv("EMBEDEVAL_NATIVE_SIM_BOARD", "native_sim/native/64")
        assert planned_verification_level(_case(tmp_path)) == V.RUNTIME

    def test_hardware_board_is_compile_only(
        self, tmp_path: Path, build_docker: None
    ) -> None:
        case = _case(tmp_path, expected_output=True, build_board="nrf52840dk/nrf52840")
        assert planned_verification_level(case) == V.COMPILE

    def test_l2_skip_is_compile_only(self, tmp_path: Path, build_docker: None) -> None:
        case = _case(tmp_path, expected_output=True, l2_skip=True)
        assert planned_verification_level(case) == V.COMPILE

    def test_l1_skip_is_static(self, tmp_path: Path, build_docker: None) -> None:
        case = _case(tmp_path, expected_output=True, l1_skip=True)
        assert planned_verification_level(case) == V.STATIC

    def test_no_cmakelists_is_static(self, tmp_path: Path, build_docker: None) -> None:
        assert planned_verification_level(_case(tmp_path, cmake=False)) == V.STATIC

    def test_build_disabled_is_static(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("EMBEDEVAL_ENABLE_BUILD", raising=False)
        case = _case(tmp_path, expected_output=True)
        assert planned_verification_level(case) == V.STATIC

    def test_esp_idf_without_idf_path_is_static(
        self, tmp_path: Path, build_docker: None
    ) -> None:
        case = _case(tmp_path, cmake=False, platform="esp_idf", sdk="esp-idf")
        assert planned_verification_level(case) == V.STATIC

    def test_esp_idf_with_idf_path_is_compile(
        self,
        tmp_path: Path,
        build_docker: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("IDF_PATH", "/opt/esp-idf")
        case = _case(tmp_path, cmake=False, platform="esp_idf", sdk="esp-idf")
        assert planned_verification_level(case) == V.COMPILE

    def test_stm32_without_hal_path_is_static(
        self, tmp_path: Path, build_docker: None
    ) -> None:
        case = _case(tmp_path, cmake=False, platform="stm32_hal", sdk="stm32-hal")
        assert planned_verification_level(case) == V.STATIC

    def test_missing_metadata_falls_back_to_file_markers(
        self, tmp_path: Path, build_docker: None
    ) -> None:
        case = _case(tmp_path, expected_output=True)
        (case / "metadata.yaml").unlink()
        assert planned_verification_level(case) == V.RUNTIME_OUTPUT


def test_evaluate_records_level_even_when_l0_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A FAIL@L0 on a runtime case must still count in the runtime slice:
    # the level describes how the case is verified, not how far it got.
    monkeypatch.delenv("EMBEDEVAL_ENABLE_BUILD", raising=False)
    case = _case(tmp_path, cmake=False)
    (case / "checks" / "static.py").write_text(
        "from embedeval.models import CheckDetail\n"
        "def run_checks(code):\n"
        "    return [CheckDetail(check_name='x', passed=False, expected='',"
        " actual='', check_type='static')]\n",
        encoding="utf-8",
    )
    result = evaluate(case, "int main(void) { return 0; }")
    assert result.failed_at_layer == 0
    assert result.verification == V.STATIC


def _result(
    case_id: str,
    passed: bool,
    level: VerificationLevel | None,
    model: str = "m",
    attempt: int = 1,
) -> EvalResult:
    return EvalResult(
        case_id=case_id,
        category=CaseCategory.TIMER,
        sdk=Sdk.ZEPHYR,
        model=model,
        attempt=attempt,
        generated_code="int main(void) { return 0; }",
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
        tier=CaseTier.CORE,
        verification=level,
    )


class TestScorer:
    def test_per_level_scores_and_executed_slice(self) -> None:
        results = [
            _result("a", True, V.STATIC),
            _result("b", True, V.STATIC),
            _result("c", False, V.COMPILE),
            _result("d", True, V.RUNTIME),
            _result("e", False, V.RUNTIME_OUTPUT),
            _result("f", False, V.RUNTIME_OUTPUT),
        ]
        report = score(results)
        by_level = {vs.level: vs for vs in report.verification_scores}
        assert by_level[V.STATIC].pass_at_1 == 1.0
        assert by_level[V.STATIC].total_cases == 2
        assert by_level[V.COMPILE].passed_cases == 0
        assert by_level[V.RUNTIME_OUTPUT].total_cases == 2
        ms = report.models[0]
        assert ms.executed_cases == 3
        assert ms.pass_at_1_executed == pytest.approx(1 / 3)
        # Headline is untouched: 3 of 6 passed.
        assert ms.pass_at_1 == pytest.approx(0.5)

    def test_results_without_level_are_left_out(self) -> None:
        report = score([_result("a", True, None), _result("b", False, None)])
        assert report.verification_scores == []
        assert report.models[0].pass_at_1_executed is None
        assert report.models[0].executed_cases == 0

    def test_no_executed_cases_gives_none_not_zero(self) -> None:
        # 0% would read as "fails everything at runtime"; None says "unmeasured".
        report = score([_result("a", True, V.STATIC)])
        assert report.models[0].pass_at_1_executed is None

    def test_multi_model_and_multi_attempt(self) -> None:
        results = [
            _result("a", True, V.RUNTIME, model="x", attempt=1),
            _result("a", False, V.RUNTIME, model="x", attempt=2),
            _result("a", False, V.RUNTIME, model="y"),
        ]
        report = score(results)
        rows = {(vs.model, vs.level): vs for vs in report.verification_scores}
        assert rows[("x", V.RUNTIME)].total_cases == 1
        assert rows[("x", V.RUNTIME)].passed_cases == 1
        assert rows[("x", V.RUNTIME)].pass_at_1 == pytest.approx(0.5)
        assert rows[("y", V.RUNTIME)].passed_cases == 0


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
    )


class TestTrackerRoundTrip:
    def test_level_survives_partial_run_merge(self, tmp_path: Path) -> None:
        tracker = update_tracker(
            TrackerData(),
            [_result("old-001", True, V.RUNTIME_OUTPUT)],
            tmp_path,
            "m",
        )
        assert tracker.results["m"]["old-001"].verification == "runtime_output"
        merged = _build_comprehensive_results(
            [_result("new-001", False, V.STATIC)],
            tracker,
            "m",
            {"old-001": _meta("old-001"), "new-001": _meta("new-001")},
        )
        levels = {r.case_id: r.verification for r in merged}
        assert levels == {"new-001": V.STATIC, "old-001": V.RUNTIME_OUTPUT}

    def test_pre_field_tracker_entry_loads_as_none(self) -> None:
        data = {
            "results": {
                "m": {
                    "a": {
                        "case_id": "a",
                        "model": "m",
                        "passed": True,
                        "case_git_hash": "h",
                        "tested_at": "2026-01-01T00:00:00+00:00",
                    }
                }
            }
        }
        tracker = TrackerData.model_validate(data)
        assert tracker.results["m"]["a"].verification is None
        merged = _build_comprehensive_results([], tracker, "m", {"a": _meta("a")})
        assert merged[0].verification is None

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("compile", V.COMPILE), (None, None), ("hil", None), ("", None)],
    )
    def test_parse_verification(
        self, raw: str | None, expected: VerificationLevel | None
    ) -> None:
        assert _parse_verification(raw) == expected


class TestReporter:
    def test_breakdown_lists_levels_and_executed_row(self, tmp_path: Path) -> None:
        report = score(
            [
                _result("a", True, V.STATIC),
                _result("b", False, V.RUNTIME_OUTPUT),
            ]
        )
        out = tmp_path / "LEADERBOARD.md"
        generate_leaderboard([report], out)
        text = out.read_text(encoding="utf-8")
        assert "## Verification Breakdown" in text
        assert "| m | static | 100.0% | 1 | 1 |" in text
        assert "| m | runtime_output | 0.0% | 0 | 1 |" in text
        assert "| m | **executed** | **0.0%** | - | 1 |" in text
        # Breakdown sits right after the model table, before tiers.
        assert text.index("## Verification Breakdown") < text.index("## Tier")

    def test_breakdown_omitted_without_levels(self) -> None:
        assert _verification_breakdown([score([_result("a", True, None)])]) == []

    def test_executed_row_omitted_when_nothing_ran(self) -> None:
        lines = _verification_breakdown([score([_result("a", True, V.STATIC)])])
        assert any("| static |" in line for line in lines)
        assert not any(
            line.startswith("|") and "**executed**" in line for line in lines
        )


class TestRescoreSummary:
    @staticmethod
    def _load() -> object:
        import importlib.util
        import sys

        script = Path(__file__).resolve().parent.parent / "scripts" / "rescore_run.py"
        spec = importlib.util.spec_from_file_location("rescore_run_vl", script)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules["rescore_run_vl"] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_counts_per_level(self) -> None:
        mod = self._load()
        summary = mod._verification_summary(  # type: ignore[attr-defined]
            [
                _result("a", True, V.STATIC),
                _result("b", False, V.STATIC),
                _result("c", True, V.RUNTIME_OUTPUT),
            ]
        )
        assert summary == "runtime_output 1/1, static 1/2"

    def test_missing_level_reported_as_unknown(self) -> None:
        mod = self._load()
        summary = mod._verification_summary(  # type: ignore[attr-defined]
            [_result("a", False, None)]
        )
        assert summary == "unknown 0/1"

    def test_empty_input(self) -> None:
        mod = self._load()
        assert mod._verification_summary([]) == ""  # type: ignore[attr-defined]
