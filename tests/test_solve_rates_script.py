"""Tests for scripts/solve_rates.py (solve rates beside authored labels)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from embedeval.models import EvalResult, LayerResult, TokenUsage

ROOT = Path(__file__).parent.parent


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "solve_rates", ROOT / "scripts" / "solve_rates.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_case(root: Path, case_id: str, difficulty: str) -> None:
    case = root / "zephyr" / case_id
    case.mkdir(parents=True)
    (case / "metadata.yaml").write_text(
        f"id: {case_id}\ncategory: timer\ndifficulty: {difficulty}\n"
        "title: t\ndescription: d\ntags: [timer]\nsdk: zephyr\n"
        "platform: native_sim\nestimated_tokens: 100\nsdk_version: 4.1.0\n"
    )


def _write_run(run: Path, outcomes: dict[str, bool]) -> None:
    details = run / "details"
    details.mkdir(parents=True)
    for case_id, passed in outcomes.items():
        r = EvalResult(
            case_id=case_id,
            model="m",
            attempt=1,
            generated_code="int main(void) { return 0; }",
            layers=[
                LayerResult(
                    layer=0,
                    name="static",
                    passed=passed,
                    details=[],
                    duration_seconds=0.0,
                )
            ],
            passed=passed,
            failed_at_layer=None if passed else 0,
            duration_seconds=0.0,
            token_usage=TokenUsage(input_tokens=0, output_tokens=0, total_tokens=0),
            cost_usd=0.0,
        )
        (details / f"{case_id}.json").write_text(r.model_dump_json())


def test_report_keeps_authored_labels(tmp_path: Path) -> None:
    cases = tmp_path / "cases"
    _write_case(cases, "timer-901", "hard")
    _write_case(cases, "timer-902", "easy")
    _write_run(tmp_path / "n1", {"timer-901": True, "timer-902": False})
    _write_run(tmp_path / "n2", {"timer-901": True, "timer-902": True})
    out = tmp_path / "SOLVE.md"

    rc = _load_script().main(
        [
            "--runs",
            str(tmp_path / "n1"),
            str(tmp_path / "n2"),
            "--cases",
            str(cases),
            "--output",
            str(out),
        ]
    )

    assert rc == 0
    md = out.read_text()
    assert "| timer-902 | 50% | easy | timer |" in md
    assert "| hard | 1 | 100.0% | 1 |" in md
    # The script must not touch metadata: labels stay authored.
    assert (
        "difficulty: easy"
        in (cases / "zephyr" / "timer-902" / "metadata.yaml").read_text()
    )


def test_run_without_details_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = tmp_path / "cases"
    _write_case(cases, "timer-901", "hard")
    (tmp_path / "empty").mkdir()

    rc = _load_script().main(["--runs", str(tmp_path / "empty"), "--cases", str(cases)])

    assert rc == 1
    assert "no details" in capsys.readouterr().err


def test_result_for_unknown_case_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = tmp_path / "cases"
    _write_case(cases, "timer-901", "hard")
    _write_run(tmp_path / "n1", {"timer-901": True, "gone-001": False})

    rc = _load_script().main(["--runs", str(tmp_path / "n1"), "--cases", str(cases)])

    assert rc == 1
    assert "no metadata" in capsys.readouterr().err
