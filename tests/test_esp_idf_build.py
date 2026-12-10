"""ESP-IDF Docker build (L1) and QEMU run (L2): commands, judging, isolation."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from embedeval import esp_idf
from embedeval.evaluator import (
    _esp_idf_env_available,
    _run_runtime_esp_idf,
    evaluate,
)


def _esp_case(root: Path, name: str = "esp-x-001", **extra: object) -> Path:
    case = root / "esp-idf" / name
    (case / "checks").mkdir(parents=True)
    meta = {
        "id": name,
        "category": "timer",
        "difficulty": "easy",
        "title": "t",
        "description": "d",
        "tags": [],
        "platform": "esp_idf",
        "sdk": "esp-idf",
        "estimated_tokens": 1,
        "sdk_version": "5.4",
        **extra,
    }
    (case / "metadata.yaml").write_text(yaml.dump(meta), encoding="utf-8")
    return case


def _completed(code: int, out: str = "") -> MagicMock:
    result = MagicMock()
    result.returncode = code
    result.stdout = out
    result.stderr = ""
    return result


BOOT = "I (10) boot: ESP-IDF v5.4.1\nI (1551) main_task: Calling app_main()\n"


class TestPrepareProject:
    def test_writes_project_with_answer(self, tmp_path: Path) -> None:
        case = _esp_case(tmp_path)
        project = esp_idf.prepare_project(case, "void app_main(void) {}")
        try:
            assert (project / "main" / "main.c").read_text() == "void app_main(void) {}"
            assert "project.cmake" in (project / "CMakeLists.txt").read_text()
            # No REQUIRES: main may include any SDK component.
            assert "REQUIRES" not in (project / "main" / "CMakeLists.txt").read_text()
        finally:
            import shutil

            shutil.rmtree(project)

    def test_copies_case_sdkconfig_and_partitions(self, tmp_path: Path) -> None:
        case = _esp_case(tmp_path)
        (case / "sdkconfig.defaults").write_text("CONFIG_BT_ENABLED=y\n")
        (case / "partitions.csv").write_text("nvs, data, nvs, , 0x6000\n")
        project = esp_idf.prepare_project(case, "")
        try:
            text = (project / "sdkconfig.defaults").read_text()
            assert text == "CONFIG_BT_ENABLED=y\n"
            assert (project / "partitions.csv").is_file()
        finally:
            import shutil

            shutil.rmtree(project)

    def test_never_writes_into_case_dir(self, tmp_path: Path) -> None:
        case = _esp_case(tmp_path)
        before = sorted(p.relative_to(case) for p in case.rglob("*"))
        project = esp_idf.prepare_project(case, "int x;")
        import shutil

        shutil.rmtree(project)
        assert sorted(p.relative_to(case) for p in case.rglob("*")) == before


class TestCommands:
    def test_build_command_stops_inside_container(self, tmp_path: Path) -> None:
        cmd = esp_idf.build_command(tmp_path, "esp32", 300)
        assert cmd[:3] == ["docker", "run", "--rm"]
        i = cmd.index(esp_idf.image())
        assert cmd[i + 1 : i + 4] == ["timeout", "--signal=KILL", "300"]
        assert cmd[-2:] == ["-DIDF_TARGET=esp32", "build"]
        assert f"{esp_idf.CCACHE_VOLUME}:/root/.ccache" in cmd

    def test_qemu_command_is_bounded(self, tmp_path: Path) -> None:
        cmd = esp_idf.qemu_command(tmp_path, 7)
        assert cmd[-5:] == ["timeout", "--signal=KILL", "7", "idf.py", "qemu"]

    def test_image_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EMBEDEVAL_ESP_IDF_IMAGE", "my/idf:test")
        assert esp_idf.image() == "my/idf:test"

    def test_target_defaults_to_esp32(self) -> None:
        assert esp_idf.target_for(None) == "esp32"
        assert esp_idf.target_for("esp32c3") == "esp32c3"


class TestPanicAndOutput:
    @pytest.mark.parametrize(
        "line",
        [
            "Guru Meditation Error: Core  0 panic'ed (LoadProhibited)",
            "abort() was called at PC 0x400d1234 on core 0",
            "assert failed: xQueueSend queue.c:123",
            "***ERROR*** A stack overflow in task main has been detected.",
        ],
    )
    def test_panics_detected(self, line: str) -> None:
        assert esp_idf.find_panic(BOOT + line) is not None

    def test_clean_log_has_no_panic(self) -> None:
        assert esp_idf.find_panic(BOOT + "Timer fired: count = 1\n") is None

    def test_app_output_excludes_boot_lines(self) -> None:
        assert esp_idf.app_output(BOOT + "hello\n") == "\nhello\n"
        assert "ESP-IDF" not in esp_idf.app_output(BOOT)

    def test_app_output_empty_when_app_never_ran(self) -> None:
        assert esp_idf.app_output("I (10) boot: ...\n") == ""


class TestEnvAvailable:
    def test_docker_mode_needs_no_idf_path(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}, clear=True):
            assert _esp_idf_env_available() is True

    def test_skip_mode_unavailable_even_with_idf_path(self) -> None:
        with patch.dict("os.environ", {"IDF_PATH": "/opt/idf"}, clear=True):
            assert _esp_idf_env_available() is False


class TestRuntime:
    def _project(self, tmp_path: Path) -> Path:
        project = tmp_path / "proj"
        (project / "build").mkdir(parents=True)
        return project

    def test_l2_skip_is_not_run(self, tmp_path: Path) -> None:
        case = _esp_case(tmp_path, l2_skip=True)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, self._project(tmp_path))
        assert result.passed and result.details[0].check_name == "runtime_skip"

    def test_no_build_is_not_run(self, tmp_path: Path) -> None:
        case = _esp_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, None)
        assert result.details[0].check_name == "runtime_skip"

    @patch("embedeval.evaluator.subprocess.run")
    def test_clean_run_passes(self, run: MagicMock, tmp_path: Path) -> None:
        run.return_value = _completed(137, BOOT + "Timer fired\n")
        case = _esp_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, self._project(tmp_path))
        assert result.passed

    @patch("embedeval.evaluator.subprocess.run")
    def test_panic_fails_even_though_qemu_was_killed(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        log = BOOT + "Guru Meditation Error: Core 0 panic'ed\n" + "I (9) boot: x\n" * 50
        run.return_value = _completed(137, log)
        case = _esp_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, self._project(tmp_path))
        assert not result.passed
        assert result.error is not None and "Guru Meditation" in result.error

    @patch("embedeval.evaluator.subprocess.run")
    def test_app_never_started_fails(self, run: MagicMock, tmp_path: Path) -> None:
        run.return_value = _completed(137, "I (10) boot: loading\n")
        case = _esp_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, self._project(tmp_path))
        assert not result.passed

    @patch("embedeval.evaluator.subprocess.run")
    def test_keywords_must_come_from_app(self, run: MagicMock, tmp_path: Path) -> None:
        # "ESP-IDF" is printed by the bootloader, not the app.
        run.return_value = _completed(137, BOOT + "Timer fired\n")
        case = _esp_case(tmp_path)
        (case / "checks" / "expected_output.txt").write_text("Timer fired\nESP-IDF\n")
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, self._project(tmp_path))
        assert not result.passed
        assert "ESP-IDF" in result.details[-1].actual

    @patch("embedeval.evaluator.subprocess.run")
    def test_client_timeout_handled(self, run: MagicMock, tmp_path: Path) -> None:
        run.side_effect = subprocess.TimeoutExpired("docker", 80, output=BOOT + "ok\n")
        case = _esp_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = _run_runtime_esp_idf(case, self._project(tmp_path))
        assert result.passed


class TestEvaluateDocker:
    @patch("embedeval.evaluator.subprocess.run")
    def test_build_runs_in_temp_project_not_case(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        case = _esp_case(tmp_path, l2_skip=True)
        run.return_value = _completed(0)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = evaluate(case, "void app_main(void) {}")
        assert result.layers[1].passed
        build_calls = [c for c in run.call_args_list if "idf.py" in c.args[0]]
        assert build_calls, "idf.py build was not invoked"
        mount = next(a for a in build_calls[0].args[0] if a.endswith(":/project"))
        assert str(case) not in mount
        assert not (case / "main").exists()

    @patch("embedeval.evaluator.subprocess.run")
    def test_build_failure_reports_compiler_error(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        case = _esp_case(tmp_path, l2_skip=True)
        failed = _completed(2, "")
        failed.stdout = "/project/main/main.c:3:5: error: unknown type name 'foo'\n"
        run.return_value = failed
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = evaluate(case, "foo x;")
        assert result.failed_at_layer == 1
        assert result.layers[1].error is not None
        assert "unknown type name" in result.layers[1].error
