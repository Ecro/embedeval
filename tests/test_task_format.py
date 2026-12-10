"""Task formats (stage 8): context files build with the answer; metadata field."""

import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from embedeval.evaluator import _prepare_build_dir
from embedeval.models import CaseMetadata, TaskFormat

BASE_META = {
    "id": "x-001",
    "category": "uart",
    "difficulty": "easy",
    "title": "t",
    "description": "d",
    "tags": [],
    "platform": "native_sim",
    "sdk": "zephyr",
    "estimated_tokens": 1,
    "sdk_version": "4.1.0",
}


def _case(tmp_path: Path, context: dict[str, str]) -> Path:
    case = tmp_path / "x-001"
    (case / "context").mkdir(parents=True)
    (case / "CMakeLists.txt").write_text("cmake")
    (case / "metadata.yaml").write_text(yaml.dump(BASE_META))
    for name, text in context.items():
        (case / "context" / name).write_text(text)
    return case


class TestContextFilesInBuild:
    def test_extend_modules_copied_next_to_answer(self, tmp_path: Path) -> None:
        case = _case(tmp_path, {"ringbuf.h": "/* h */", "ringbuf.c": "/* c */"})
        build = _prepare_build_dir(case, "int main(void) { return 0; }")
        try:
            assert (build / "src" / "ringbuf.h").read_text() == "/* h */"
            assert (build / "src" / "ringbuf.c").read_text() == "/* c */"
            assert "int main" in (build / "src" / "main.c").read_text()
        finally:
            shutil.rmtree(build)

    def test_fix_case_main_replaced_by_answer(self, tmp_path: Path) -> None:
        case = _case(tmp_path, {"main.c": "/* buggy original */"})
        build = _prepare_build_dir(case, "/* fixed */")
        try:
            assert (build / "src" / "main.c").read_text() == "/* fixed */"
            assert (case / "context" / "main.c").read_text() == "/* buggy original */"
        finally:
            shutil.rmtree(build)

    def test_non_c_context_files_not_copied(self, tmp_path: Path) -> None:
        case = _case(tmp_path, {"log.txt": "boot log", "notes.md": "x"})
        build = _prepare_build_dir(case, "/* a */")
        try:
            assert sorted(p.name for p in (build / "src").iterdir()) == ["main.c"]
        finally:
            shutil.rmtree(build)

    def test_no_context_dir(self, tmp_path: Path) -> None:
        case = tmp_path / "y"
        case.mkdir()
        (case / "CMakeLists.txt").write_text("cmake")
        build = _prepare_build_dir(case, "/* a */")
        try:
            assert sorted(p.name for p in (build / "src").iterdir()) == ["main.c"]
        finally:
            shutil.rmtree(build)


class TestTaskFormatField:
    def test_defaults_to_generate(self) -> None:
        assert CaseMetadata(**BASE_META).task_format is TaskFormat.GENERATE

    @pytest.mark.parametrize("value", ["generate", "implicit", "fix", "extend"])
    def test_accepts_formats(self, value: str) -> None:
        meta = CaseMetadata(**{**BASE_META, "task_format": value})
        assert meta.task_format.value == value

    def test_rejects_unknown(self) -> None:
        with pytest.raises(ValidationError):
            CaseMetadata(**{**BASE_META, "task_format": "review"})


def _result(case_id: str, fmt: TaskFormat | None, passed: bool):
    from embedeval.models import EvalResult, TokenUsage

    return EvalResult(
        case_id=case_id,
        category="uart",
        model="m",
        attempt=1,
        generated_code="x",
        layers=[],
        passed=passed,
        duration_seconds=0.0,
        token_usage=TokenUsage(input_tokens=0, output_tokens=0, total_tokens=0),
        cost_usd=0.0,
        task_format=fmt,
    )


class TestTaskFormatScores:
    def test_scores_per_format(self) -> None:
        from embedeval.scorer import _calculate_task_format_scores

        scores = _calculate_task_format_scores(
            [
                _result("a", TaskFormat.GENERATE, True),
                _result("b", TaskFormat.FIX, False),
                _result("c", TaskFormat.FIX, True),
            ]
        )
        by = {s.task_format: s for s in scores}
        assert by["generate"].pass_at_1 == 1.0
        assert (by["fix"].passed_cases, by["fix"].total_cases) == (1, 2)
        assert "implicit" not in by

    def test_results_without_format_left_out(self) -> None:
        from embedeval.scorer import _calculate_task_format_scores

        assert _calculate_task_format_scores([_result("a", None, True)]) == []

    def test_any_attempt_passing_counts(self) -> None:
        from embedeval.scorer import _calculate_task_format_scores

        scores = _calculate_task_format_scores(
            [_result("a", TaskFormat.FIX, False), _result("a", TaskFormat.FIX, True)]
        )
        assert (scores[0].passed_cases, scores[0].total_cases) == (1, 1)

    def test_breakdown_section_rendered(self) -> None:
        from embedeval.reporter import _task_format_breakdown
        from embedeval.scorer import score

        report = score([_result("a", TaskFormat.IMPLICIT, False)])
        text = "\n".join(_task_format_breakdown([report]))
        assert "## Task Format Breakdown" in text
        assert "Implicit (conditions only)" in text and "0.0% (0/1)" in text

    def test_no_section_without_formats(self) -> None:
        from embedeval.reporter import _task_format_breakdown
        from embedeval.scorer import score

        assert _task_format_breakdown([score([_result("a", None, True)])]) == []

    def test_evaluate_records_format(self, tmp_path: Path) -> None:
        from unittest.mock import patch

        from embedeval.evaluator import evaluate

        case = tmp_path / "x-001"
        case.mkdir()
        meta = {**BASE_META, "task_format": "fix"}
        (case / "metadata.yaml").write_text(yaml.dump(meta))
        with patch.dict("os.environ", {}, clear=True):
            result = evaluate(case, "int main(void) { return 0; }")
        assert result.task_format is TaskFormat.FIX
