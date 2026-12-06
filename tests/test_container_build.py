"""Tests for container-built cases (linux_rt / ros2_jazzy) and Zephyr harnesses."""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest

from embedeval import container_build
from embedeval.evaluator import _prepare_build_dir, evaluate
from embedeval.models import EvalPlatform

METADATA = textwrap.dedent(
    """\
    id: {case_id}
    category: cobot
    difficulty: medium
    title: test case
    description: test case
    tags: [test]
    platform: {platform}
    sdk: embedded-linux
    estimated_tokens: 100
    sdk_version: test
    {extra}
    """
)


def _make_case(
    tmp_path: Path,
    *,
    platform: str = "linux_rt",
    build: str | None = "test -s src/main.c\n",
    run: str | None = None,
    expected: str | None = None,
    extra: str = "",
) -> Path:
    case = tmp_path / "ctr-case-001"
    (case / "checks").mkdir(parents=True)
    (case / "metadata.yaml").write_text(
        METADATA.format(case_id=case.name, platform=platform, extra=extra),
        encoding="utf-8",
    )
    harness = case / "harness"
    harness.mkdir()
    (harness / "support.txt").write_text("support file\n", encoding="utf-8")
    if build is not None:
        (harness / "build.sh").write_text(build, encoding="utf-8")
    if run is not None:
        (harness / "run.sh").write_text(run, encoding="utf-8")
    if expected is not None:
        (case / "checks" / "expected_output.txt").write_text(expected, encoding="utf-8")
    return case


class TestDetection:
    def test_container_case_detected(self, tmp_path: Path) -> None:
        assert container_build.is_container_case(_make_case(tmp_path))

    def test_missing_build_script_is_not_container_case(self, tmp_path: Path) -> None:
        assert not container_build.is_container_case(_make_case(tmp_path, build=None))

    def test_zephyr_platform_is_not_container_case(self, tmp_path: Path) -> None:
        assert not container_build.is_container_case(
            _make_case(tmp_path, platform="native_sim")
        )

    def test_every_container_platform_has_spec(self) -> None:
        assert EvalPlatform.LINUX_RT in container_build.CONTAINER_PLATFORMS
        assert EvalPlatform.ROS2_JAZZY in container_build.CONTAINER_PLATFORMS

    def test_image_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        spec = container_build.CONTAINER_PLATFORMS[EvalPlatform.ROS2_JAZZY]
        monkeypatch.delenv(spec.image_env, raising=False)
        assert container_build.get_image(spec) == spec.default_image
        monkeypatch.setenv(spec.image_env, "my/ros:tag")
        assert container_build.get_image(spec) == "my/ros:tag"


class TestWorkspace:
    def test_harness_copied_and_code_written(self, tmp_path: Path) -> None:
        ws = container_build.prepare_workspace(_make_case(tmp_path), "int main(void){}")
        try:
            assert (ws / "src" / "main.c").read_text() == "int main(void){}"
            assert (ws / "support.txt").is_file()
            assert (ws / "build.sh").is_file()
        finally:
            subprocess.run(["rm", "-rf", str(ws)], check=True)

    def test_ros2_source_path(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path, platform="ros2_jazzy")
        ws = container_build.prepare_workspace(case, "// cpp")
        try:
            assert (ws / "src" / "hardware.cpp").read_text() == "// cpp"
        finally:
            subprocess.run(["rm", "-rf", str(ws)], check=True)

    def test_non_container_case_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError):
            container_build.prepare_workspace(_make_case(tmp_path, build=None), "x")

    def test_zephyr_build_dir_includes_harness(self, tmp_path: Path) -> None:
        case = tmp_path / "zcase"
        (case / "harness").mkdir(parents=True)
        (case / "CMakeLists.txt").write_text("# cmake\n", encoding="utf-8")
        (case / "harness" / "test_main.c").write_text(
            "int main(void){}", encoding="utf-8"
        )
        build_dir = _prepare_build_dir(case, "void f(void){}")
        try:
            assert (build_dir / "harness" / "test_main.c").is_file()
            assert (build_dir / "src" / "main.c").read_text() == "void f(void){}"
        finally:
            subprocess.run(["rm", "-rf", str(build_dir)], check=True)


class TestCompile:
    def test_local_build_pass(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path)
        ws = container_build.prepare_workspace(case, "code")
        result = container_build.run_compile(case, ws, 30, "local")
        assert result.passed
        assert result.details[0].check_name == "container_build"

    def test_local_build_failure_reports_output(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path, build="echo 'main.c:1: error: boom' >&2\nexit 3\n")
        ws = container_build.prepare_workspace(case, "code")
        result = container_build.run_compile(case, ws, 30, "local")
        assert not result.passed
        assert result.details[0].actual == "exit code 3"
        assert "error: boom" in (result.error or "")

    def test_build_timeout_fails(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path, build="sleep 5\n")
        ws = container_build.prepare_workspace(case, "code")
        result = container_build.run_compile(case, ws, 1, "local")
        assert not result.passed
        assert "timed out" in (result.details[0].actual or "")

    def test_skip_mode_passes_without_running(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path, build="exit 1\n")
        result = container_build.run_compile(case, None, 30, "skip")
        assert result.passed
        assert result.details[0].check_type == "environment"

    def test_docker_command_isolated_with_inner_timeout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        case = _make_case(tmp_path)
        ws = container_build.prepare_workspace(case, "code")
        seen: dict[str, list[str]] = {}

        def fake_run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess:
            seen["argv"] = argv
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(container_build.subprocess, "run", fake_run)
        result = container_build.run_compile(case, ws, 120, "docker")
        argv = seen["argv"]
        assert result.passed
        assert argv[:3] == ["docker", "run", "--rm"]
        assert argv[argv.index("--network") + 1] == "none"
        assert f"{ws}:/workspace" in argv
        image_at = argv.index("embedeval-linux-rt:latest")
        assert argv[image_at + 1 :] == [
            "timeout",
            "--signal=KILL",
            "120",
            "bash",
            "build.sh",
        ]


class TestRuntime:
    def test_no_run_script_skips(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path)
        result = container_build.run_runtime(case, None, "local")
        assert result.passed
        assert result.details[0].check_name == "runtime_skip"

    def test_expected_output_matched(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path, run="echo HARNESS_OK\n", expected="HARNESS_OK\n")
        ws = container_build.prepare_workspace(case, "code")
        result = container_build.run_runtime(case, ws, "local")
        assert result.passed
        assert [d.check_name for d in result.details] == [
            "runtime_exit",
            "output_validation",
        ]

    def test_missing_keyword_fails(self, tmp_path: Path) -> None:
        case = _make_case(tmp_path, run="echo something\n", expected="HARNESS_OK\n")
        ws = container_build.prepare_workspace(case, "code")
        result = container_build.run_runtime(case, ws, "local")
        assert not result.passed
        assert "HARNESS_OK" in (result.details[1].actual or "")

    def test_nonzero_exit_fails_even_with_keywords(self, tmp_path: Path) -> None:
        case = _make_case(
            tmp_path, run="echo HARNESS_OK\nexit 1\n", expected="HARNESS_OK\n"
        )
        ws = container_build.prepare_workspace(case, "code")
        result = container_build.run_runtime(case, ws, "local")
        assert not result.passed
        assert result.details[0].actual == "exit code 1"


class TestEvaluatorIntegration:
    def test_full_pipeline_local(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EMBEDEVAL_ENABLE_BUILD", "local")
        case = _make_case(
            tmp_path,
            build="grep -qx ok src/main.c\n",
            run="echo HARNESS_OK\n",
            expected="HARNESS_OK\n",
        )
        result = evaluate(case, "ok")
        assert result.passed
        assert result.layers[1].details[0].check_name == "container_build"
        assert result.layers[2].details[0].check_name == "runtime_exit"

    def test_compile_failure_stops_pipeline(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EMBEDEVAL_ENABLE_BUILD", "local")
        case = _make_case(tmp_path, build="grep -qx ok src/main.c\n", run="echo x\n")
        result = evaluate(case, "broken")
        assert not result.passed
        assert result.failed_at_layer == 1

    def test_l1_skip_honoured(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EMBEDEVAL_ENABLE_BUILD", "local")
        case = _make_case(
            tmp_path, build="exit 1\n", run="exit 1\n", extra="l1_skip: true"
        )
        result = evaluate(case, "anything")
        assert result.passed
        assert "l1_skip" in (result.layers[1].details[0].actual or "")
        assert "l1_skip" in (result.layers[2].details[0].actual or "")
