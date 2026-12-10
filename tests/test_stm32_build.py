"""STM32 HAL Docker build (L1): command, prompt line, evaluator routing."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from embedeval import stm32
from embedeval.evaluator import _stm32_env_available, evaluate
from embedeval.runner import _inject_board_target, load_case_metadata

DOCKERFILE = Path(__file__).parent.parent / "docker" / "stm32" / "Dockerfile"


def _stm32_case(root: Path, sdk: str = "stm32-hal", **extra: object) -> Path:
    case = root / sdk / "stm32-x-001"
    (case / "checks").mkdir(parents=True)
    meta = {
        "id": "stm32-x-001",
        "category": "gpio-basic",
        "difficulty": "easy",
        "title": "t",
        "description": "d",
        "tags": [],
        "platform": "stm32_hal",
        "sdk": sdk,
        "estimated_tokens": 1,
        "sdk_version": "1.8",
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


class TestCommand:
    def test_runs_as_host_user_with_inner_timeout(self, tmp_path: Path) -> None:
        cmd = stm32.build_command(tmp_path, 120)
        assert cmd[:3] == ["docker", "run", "--rm"]
        assert cmd[cmd.index("--user") + 1].count(":") == 1
        assert f"{tmp_path}:/work" in cmd
        i = cmd.index(stm32.image())
        assert cmd[i + 1 :] == ["timeout", "--signal=KILL", "120", "stm32-build"]

    def test_image_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EMBEDEVAL_STM32_IMAGE", "x/stm32:t")
        assert stm32.image() == "x/stm32:t"

    def test_versions_match_dockerfile(self) -> None:
        # Prompts promise these releases; the image must pin the same ones.
        text = DOCKERFILE.read_text()
        assert f"ARG HAL_VERSION={stm32.HAL_VERSION}." in text
        assert f"ARG FREERTOS_VERSION={stm32.FREERTOS_VERSION}." in text


class TestTargetLine:
    def test_hal_line_names_chip_and_provided_systick(self) -> None:
        line = stm32.target_line(freertos=False)
        assert stm32.CHIP in line and stm32.HAL_VERSION in line
        assert "SysTick_Handler" in line
        assert "FreeRTOS" not in line

    def test_freertos_line_describes_config(self) -> None:
        line = stm32.target_line(freertos=True)
        assert f"FreeRTOS {stm32.FREERTOS_VERSION}" in line
        assert "FreeRTOSConfig.h" in line and "PendSV_Handler" in line

    @pytest.mark.parametrize("sdk,rtos", [("stm32-hal", False), ("freertos", True)])
    def test_injected_into_prompt(self, tmp_path: Path, sdk: str, rtos: bool) -> None:
        meta = load_case_metadata(_stm32_case(tmp_path, sdk=sdk))
        assert meta is not None
        out = _inject_board_target("Write it.", meta)
        assert out.endswith(stm32.target_line(freertos=rtos) + "\n")


class TestEvaluator:
    def test_docker_mode_is_available(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}, clear=True):
            assert _stm32_env_available() is True

    def test_skip_mode_auto_passes(self, tmp_path: Path) -> None:
        case = _stm32_case(tmp_path)
        with patch.dict("os.environ", {}, clear=True):
            result = evaluate(case, "int main(void) { return 0; }")
        assert result.layers[1].details[0].check_name == "stm32_available"

    @patch("embedeval.evaluator.subprocess.run")
    def test_docker_build_failure_fails_l1(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        run.return_value = _completed(
            1, "main.c:9: undefined reference to `HAL_GPIO_Toggle'\n"
        )
        case = _stm32_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = evaluate(case, "int main(void) { HAL_GPIO_Toggle(); }")
        assert result.failed_at_layer == 1
        assert result.layers[1].details[0].check_name == "stm32_build"
        assert "undefined reference" in (result.layers[1].error or "")
        assert any("stm32-build" in c.args[0] for c in run.call_args_list)

    @patch("embedeval.evaluator.subprocess.run")
    def test_docker_build_success_passes_l1_not_run(
        self, run: MagicMock, tmp_path: Path
    ) -> None:
        run.return_value = _completed(0)
        case = _stm32_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = evaluate(case, "int main(void) { return 0; }")
        assert result.layers[1].passed
        assert result.layers[2].details[0].check_name == "runtime_skip"
        assert not (case / "main.c").exists()

    @patch("embedeval.evaluator.subprocess.run")
    def test_docker_client_timeout(self, run: MagicMock, tmp_path: Path) -> None:
        run.side_effect = subprocess.TimeoutExpired("docker", 330)
        case = _stm32_case(tmp_path)
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            result = evaluate(case, "int main(void) { for (;;); }")
        assert result.failed_at_layer == 1
        assert "timed out" in (result.layers[1].error or "")
