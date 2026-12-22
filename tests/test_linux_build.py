"""Embedded-linux Docker build (L1): command, spec, routing, case consistency."""

import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml
from pydantic import ValidationError

from embedeval import linux_build
from embedeval.evaluator import evaluate, missing_images
from embedeval.models import CaseMetadata, LinuxCheckSpec, VerificationLevel
from embedeval.runner import discover_cases, load_case_metadata
from embedeval.verification import classify_case

ROOT = Path(__file__).parent.parent
DOCKER_DIR = ROOT / "docker" / "linux"
DOCKER_MODE = {"EMBEDEVAL_ENABLE_BUILD": "docker"}

LINUX_CASES = [
    (d, m) for d, m in discover_cases(ROOT / "cases") if m.linux_check is not None
]


def _linux_case(root: Path, check: dict[str, str] | None = None) -> Path:
    case = root / "embedded-linux" / "linux-x-001"
    (case / "checks").mkdir(parents=True)
    meta = {
        "id": "linux-x-001",
        "category": "linux-driver",
        "difficulty": "easy",
        "title": "t",
        "description": "d",
        "tags": [],
        "platform": "docker_only",
        "sdk": "embedded-linux",
        "estimated_tokens": 1,
        "sdk_version": "6.8",
        "linux_check": check or {"kind": "module", "kernel": "6.8"},
    }
    (case / "metadata.yaml").write_text(yaml.dump(meta), encoding="utf-8")
    return case


def _completed(code: int, out: str = "", err: str = "") -> MagicMock:
    return MagicMock(returncode=code, stdout=out, stderr=err)


class TestCommand:
    def test_module_names_kernel_and_is_sandboxed(self, tmp_path: Path) -> None:
        cmd = linux_build.build_command(tmp_path, "module", "5.15", 120.5)
        assert f"{tmp_path}:/work:ro" in cmd
        assert cmd[cmd.index("--network") + 1] == "none"
        assert cmd[cmd.index(linux_build.image()) + 1 :] == [
            "timeout",
            "--signal=KILL",
            "120",
            "linux-build",
            "module",
            "5.15",
        ]

    def test_other_kinds_have_no_kernel_argument(self, tmp_path: Path) -> None:
        assert linux_build.build_command(tmp_path, "udev", None, 60)[-1] == "udev"

    def test_image_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EMBEDEVAL_LINUX_IMAGE", "x/linux:t")
        assert linux_build.image() == "x/linux:t"


class TestSpec:
    def test_module_needs_a_kernel(self) -> None:
        with pytest.raises(ValidationError, match="kind 'module' only"):
            LinuxCheckSpec(kind="module")

    def test_kernel_is_for_modules_only(self) -> None:
        with pytest.raises(ValidationError, match="kind 'module' only"):
            LinuxCheckSpec(kind="bpf", kernel="6.8")

    def test_unknown_kernel_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            LinuxCheckSpec.model_validate({"kind": "module", "kernel": "4.19"})


class TestEvaluator:
    def test_skip_mode_auto_passes(self, tmp_path: Path) -> None:
        with patch.dict(os.environ, {}, clear=True):
            result = evaluate(_linux_case(tmp_path), "int x;")
        assert result.layers[1].passed

    @patch("embedeval.evaluator.subprocess.run")
    def test_build_error_fails_l1(self, run: MagicMock, tmp_path: Path) -> None:
        run.return_value = _completed(
            2, "answer.c:9:5: error: implicit declaration of 'reset_control_get'\n"
        )
        with patch.dict(os.environ, DOCKER_MODE):
            result = evaluate(_linux_case(tmp_path), "int x;")
        assert result.failed_at_layer == 1
        assert result.layers[1].details[0].check_name == "linux_build"
        assert "reset_control_get" in (result.layers[1].error or "")

    @patch("embedeval.evaluator.subprocess.run")
    def test_build_success_is_not_run(self, run: MagicMock, tmp_path: Path) -> None:
        run.return_value = _completed(0)
        with patch.dict(os.environ, DOCKER_MODE):
            result = evaluate(_linux_case(tmp_path), "int x;")
        assert result.layers[1].passed
        assert run.call_count == 1

    @patch("embedeval.evaluator.subprocess.run")
    def test_docker_failure_is_not_a_verdict(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        run.return_value = _completed(125, err="Unable to find image")
        with patch.dict(os.environ, DOCKER_MODE):
            with pytest.raises(RuntimeError, match="Unable to find image"):
                evaluate(_linux_case(tmp_path), "int x;")

    @patch("embedeval.evaluator.subprocess.run")
    def test_client_timeout_fails_l1(self, run: MagicMock, tmp_path: Path) -> None:
        run.side_effect = subprocess.TimeoutExpired("docker", 330)
        with patch.dict(os.environ, DOCKER_MODE):
            result = evaluate(_linux_case(tmp_path), "int x;")
        assert result.failed_at_layer == 1
        assert "timed out" in (result.layers[1].error or "")


class TestMissingImages:
    @patch("embedeval.evaluator.subprocess.run")
    def test_reports_absent_image_once(self, run: MagicMock, tmp_path: Path) -> None:
        run.return_value = _completed(1)
        case = _linux_case(tmp_path)
        with patch.dict(os.environ, DOCKER_MODE):
            assert missing_images([case, case]) == [linux_build.image()]
        assert run.call_count == 1

    @patch("embedeval.evaluator.subprocess.run")
    def test_present_image(self, run: MagicMock, tmp_path: Path) -> None:
        run.return_value = _completed(0)
        with patch.dict(os.environ, DOCKER_MODE):
            assert missing_images([_linux_case(tmp_path)]) == []

    @patch("embedeval.evaluator.subprocess.run")
    def test_not_asked_without_docker_builds(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        with patch.dict(os.environ, {}, clear=True):
            assert missing_images([_linux_case(tmp_path)]) == []
        run.assert_not_called()


class TestCases:
    def test_cases_are_found(self) -> None:
        assert len(LINUX_CASES) >= 28

    @pytest.mark.parametrize("case", LINUX_CASES, ids=lambda c: c[1].id)
    def test_compile_level_and_kernel_in_prompt(
        self, case: tuple[Path, CaseMetadata]
    ) -> None:
        case_dir, meta = case
        assert classify_case(case_dir) == VerificationLevel.COMPILE_ONLY
        assert meta.linux_check is not None
        if meta.linux_check.kernel is not None:
            # An answer can only target a release it was told about.
            prompt = (case_dir / "prompt.md").read_text(encoding="utf-8")
            assert meta.linux_check.kernel in prompt
            assert meta.sdk_version.startswith(meta.linux_check.kernel)

    def test_image_provides_every_kernel_the_spec_allows(self) -> None:
        dockerfile = (DOCKER_DIR / "Dockerfile").read_text(encoding="utf-8")
        script = (DOCKER_DIR / "linux-build").read_text(encoding="utf-8")
        for release in ("5.15", "6.8"):
            assert f"={release}.0-" in dockerfile
            assert f"{release})" in script

    def test_loads_from_metadata(self, tmp_path: Path) -> None:
        meta = load_case_metadata(_linux_case(tmp_path, {"kind": "userspace"}))
        assert meta is not None and meta.linux_check is not None
        assert meta.linux_check.kind == "userspace"
