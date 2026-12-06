"""Tests for scripts/verify_references_build.py case selection."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml


def _load_module() -> Any:
    script = (
        Path(__file__).resolve().parent.parent
        / "scripts"
        / "verify_references_build.py"
    )
    spec = importlib.util.spec_from_file_location("verify_references_build", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_references_build"] = mod
    spec.loader.exec_module(mod)
    return mod


vrb = _load_module()


def _case(root: Path, case_id: str, *, l1_skip: bool | None) -> Path:
    case_dir = root / "zephyr" / case_id
    (case_dir / "reference").mkdir(parents=True)
    meta: dict[str, object] = {
        "id": case_id,
        "category": "timer",
        "platform": "native_sim",
        "sdk": "zephyr",
    }
    if l1_skip is not None:
        meta["l1_skip"] = l1_skip
    (case_dir / "metadata.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
    (case_dir / "CMakeLists.txt").write_text("project(x)\n", encoding="utf-8")
    (case_dir / "reference" / "main.c").write_text(
        "int main(void) { return 0; }\n", encoding="utf-8"
    )
    return case_dir


class TestIsL1Skipped:
    def test_true_flag(self, tmp_path: Path) -> None:
        assert vrb.is_l1_skipped(_case(tmp_path, "timer-001", l1_skip=True))

    def test_false_or_absent_flag(self, tmp_path: Path) -> None:
        assert not vrb.is_l1_skipped(_case(tmp_path, "timer-001", l1_skip=False))
        assert not vrb.is_l1_skipped(_case(tmp_path, "timer-002", l1_skip=None))

    def test_missing_or_malformed_metadata_is_not_skipped(self, tmp_path: Path) -> None:
        case = _case(tmp_path, "timer-001", l1_skip=True)
        (case / "metadata.yaml").write_text("id: [unclosed\n", encoding="utf-8")
        assert not vrb.is_l1_skipped(case)
        (case / "metadata.yaml").unlink()
        assert not vrb.is_l1_skipped(case)


class TestL1SkipOnlyFlag:
    def _dry_run(
        self,
        root: Path,
        extra: list[str],
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> str:
        monkeypatch.setattr(
            sys,
            "argv",
            ["verify_references_build.py", "--cases", str(root), "--dry-run", *extra],
        )
        vrb.main()
        return capsys.readouterr().out

    def test_selects_only_skipped_cases(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _case(tmp_path, "timer-001", l1_skip=True)
        _case(tmp_path, "timer-002", l1_skip=False)
        out = self._dry_run(tmp_path, ["--l1-skip-only"], monkeypatch, capsys)
        assert "Found 1 compilable cases" in out
        assert "timer-001" in out
        assert "timer-002" not in out

    def test_without_flag_selects_all(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _case(tmp_path, "timer-001", l1_skip=True)
        _case(tmp_path, "timer-002", l1_skip=False)
        out = self._dry_run(tmp_path, [], monkeypatch, capsys)
        assert "Found 2 compilable cases" in out

    def test_no_skipped_cases_selects_none(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _case(tmp_path, "timer-001", l1_skip=False)
        out = self._dry_run(tmp_path, ["--l1-skip-only"], monkeypatch, capsys)
        assert "Found 0 compilable cases" in out
