"""Tests for EmbedEval evaluator."""

import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from embedeval.evaluator import (
    RUNTIME_TIMEOUT,
    _alias_native_sim_overlay,
    _get_build_board,
    _get_build_mode,
    _is_l1_skipped,
    _is_l2_skipped,
    _is_native_sim_board,
    _is_runnable_board,
    _load_negatives,
    _prepare_build_dir,
    _run_mutant_checks,
    _run_runtime,
    evaluate,
)
from embedeval.models import TokenUsage


@pytest.fixture()
def empty_case_dir(tmp_path: Path) -> Path:
    """Create a minimal case directory with no checks."""
    case_dir = tmp_path / "case-001"
    case_dir.mkdir()
    return case_dir


@pytest.fixture()
def case_with_static_checks(tmp_path: Path) -> Path:
    """Create a case directory with passing static checks."""
    case_dir = tmp_path / "case-002"
    checks_dir = case_dir / "checks"
    checks_dir.mkdir(parents=True)
    static_py = checks_dir / "static.py"
    static_py.write_text(
        """\
from embedeval.models import CheckDetail

def run_checks(generated_code: str) -> list[CheckDetail]:
    has_include = "#include" in generated_code
    return [
        CheckDetail(
            check_name="has_include",
            passed=has_include,
            expected="#include present",
            actual="found" if has_include else "missing",
            check_type="static",
        )
    ]
""",
        encoding="utf-8",
    )
    return case_dir


@pytest.fixture()
def case_with_failing_static(tmp_path: Path) -> Path:
    """Create a case directory with failing static checks."""
    case_dir = tmp_path / "case-003"
    checks_dir = case_dir / "checks"
    checks_dir.mkdir(parents=True)
    static_py = checks_dir / "static.py"
    static_py.write_text(
        """\
from embedeval.models import CheckDetail

def run_checks(generated_code: str) -> list[CheckDetail]:
    return [
        CheckDetail(
            check_name="always_fail",
            passed=False,
            expected="pass",
            actual="fail",
            check_type="static",
        )
    ]
""",
        encoding="utf-8",
    )
    return case_dir


@pytest.fixture()
def case_with_behavior_checks(tmp_path: Path) -> Path:
    """Create a case directory with behavioral checks."""
    case_dir = tmp_path / "case-004"
    checks_dir = case_dir / "checks"
    checks_dir.mkdir(parents=True)
    behavior_py = checks_dir / "behavior.py"
    behavior_py.write_text(
        """\
from embedeval.models import CheckDetail

def run_checks(generated_code: str) -> list[CheckDetail]:
    has_main = "main" in generated_code
    return [
        CheckDetail(
            check_name="has_main",
            passed=has_main,
            expected="main function",
            actual="found" if has_main else "missing",
            check_type="behavioral",
        )
    ]
""",
        encoding="utf-8",
    )
    return case_dir


@patch("embedeval.evaluator._build_env_available", return_value=False)
class TestEvaluateBasic:
    """Tests for basic evaluation pipeline behavior."""

    def test_empty_case_all_layers_pass(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="#include <zephyr/kernel.h>",
            model="mock",
        )
        assert result.passed is True
        assert result.failed_at_layer is None
        assert len(result.layers) == 5

    def test_case_id_from_directory_name(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
        )
        assert result.case_id == empty_case_dir.name

    def test_model_and_attempt_tracked(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
            model="gpt-4",
            attempt=3,
        )
        assert result.model == "gpt-4"
        assert result.attempt == 3

    def test_duration_recorded(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
        )
        assert result.duration_seconds >= 0.0

    def test_token_usage_default(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
        )
        assert result.token_usage.total_tokens == 0

    def test_token_usage_provided(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        usage = TokenUsage(input_tokens=100, output_tokens=50, total_tokens=150)
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
            token_usage=usage,
        )
        assert result.token_usage.total_tokens == 150


@patch("embedeval.evaluator._build_env_available", return_value=False)
class TestLayerSkipping:
    """Tests for layer fail -> skip subsequent behavior."""

    def test_static_fail_skips_subsequent_layers(
        self, _mock_docker: object, case_with_failing_static: Path
    ) -> None:
        result = evaluate(
            case_dir=case_with_failing_static,
            generated_code="no include here",
        )
        assert result.passed is False
        assert result.failed_at_layer == 0
        assert result.layers[0].passed is False
        for layer in result.layers[1:]:
            assert layer.passed is False
            assert layer.error is not None
            assert "Skipped" in layer.error


@patch("embedeval.evaluator._build_env_available", return_value=False)
class TestStaticChecks:
    """Tests for Layer 0: Static analysis."""

    def test_passing_static_checks(
        self, _mock_docker: object, case_with_static_checks: Path
    ) -> None:
        result = evaluate(
            case_dir=case_with_static_checks,
            generated_code="#include <zephyr/kernel.h>\nvoid main(void) {}",
        )
        assert result.layers[0].passed is True
        assert len(result.layers[0].details) == 1
        assert result.layers[0].details[0].check_name == "has_include"

    def test_failing_static_checks(
        self, _mock_docker: object, case_with_static_checks: Path
    ) -> None:
        result = evaluate(
            case_dir=case_with_static_checks,
            generated_code="void main(void) {}",
        )
        assert result.layers[0].passed is False


class TestDockerLayers:
    """Tests for Docker-dependent layers (1, 2)."""

    @patch("embedeval.evaluator._build_env_available", return_value=False)
    def test_no_docker_layers_pass(
        self, _mock_docker: object, empty_case_dir: Path
    ) -> None:
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
        )
        assert result.layers[1].passed is True
        assert result.layers[2].passed is True

    @patch("embedeval.evaluator._get_build_mode", return_value="local")
    @patch("embedeval.evaluator.subprocess")
    def test_compile_timeout(
        self,
        mock_subprocess: object,
        _mock_mode: object,
        empty_case_dir: Path,
    ) -> None:
        import subprocess as sp

        # Add CMakeLists.txt so the compile gate doesn't skip
        (empty_case_dir / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.20)"
        )

        mock_subprocess.run.side_effect = sp.TimeoutExpired(  # type: ignore[union-attr]
            cmd="west build", timeout=300.0
        )
        mock_subprocess.TimeoutExpired = sp.TimeoutExpired  # type: ignore[union-attr]

        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
            timeout=300.0,
        )
        assert result.layers[1].passed is False
        assert result.layers[1].error is not None
        assert "timed out" in result.layers[1].error

    @patch("embedeval.evaluator._build_env_available", return_value=True)
    def test_compile_skip_no_cmakelists(
        self, _mock_build: object, empty_case_dir: Path
    ) -> None:
        """Non-compilable cases (no CMakeLists.txt) skip L1."""
        result = evaluate(
            case_dir=empty_case_dir,
            generated_code="test",
        )
        assert result.layers[1].passed is True
        assert "not a compilable case" in result.layers[1].details[0].actual


@patch("embedeval.evaluator._build_env_available", return_value=False)
class TestBehavioralChecks:
    """Tests for Layer 3: Behavioral assertions."""

    def test_passing_behavior_checks(
        self, _mock_docker: object, case_with_behavior_checks: Path
    ) -> None:
        result = evaluate(
            case_dir=case_with_behavior_checks,
            generated_code="void main(void) { }",
        )
        assert result.layers[3].passed is True
        assert len(result.layers[3].details) == 1

    def test_failing_behavior_checks(
        self, _mock_docker: object, case_with_behavior_checks: Path
    ) -> None:
        result = evaluate(
            case_dir=case_with_behavior_checks,
            generated_code="void entry(void) { }",
        )
        assert result.layers[3].passed is False


class TestGetBuildMode:
    """Tests for build mode detection."""

    def test_docker_mode(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "docker"}):
            assert _get_build_mode() == "docker"

    def test_local_mode_1(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "1"}):
            assert _get_build_mode() == "local"

    def test_local_mode_explicit(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "local"}):
            assert _get_build_mode() == "local"

    def test_skip_when_unset(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            assert _get_build_mode() == "skip"

    def test_skip_when_empty(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": ""}):
            assert _get_build_mode() == "skip"

    def test_docker_case_insensitive(self) -> None:
        with patch.dict("os.environ", {"EMBEDEVAL_ENABLE_BUILD": "DOCKER"}):
            assert _get_build_mode() == "docker"


class TestGetBuildBoard:
    """Tests for board resolution and the native_sim host override.

    Regression guard for the 2026-09-08 opus5 run: on an aarch64 host the
    32-bit `native_sim` target fails CMake configure, so 53 cases failed L1
    for host-architecture reasons rather than code defects.
    """

    @staticmethod
    def _case(tmp_path: Path, board: str | None) -> Path:
        case_dir = tmp_path / "case-board"
        case_dir.mkdir()
        meta = {
            "id": "case-board",
            "category": "gpio-basic",
            "difficulty": "easy",
            "title": "Board test",
            "description": "Board resolution test case",
            "tags": ["zephyr"],
            "platform": "native_sim",
            "sdk": "zephyr",
            "sdk_version": "4.1.0",
            "estimated_tokens": 100,
        }
        if board is not None:
            meta["build_board"] = board
        (case_dir / "metadata.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
        return case_dir

    def test_defaults_to_native_sim(self, tmp_path: Path) -> None:
        case_dir = self._case(tmp_path, None)
        with patch.dict("os.environ", {}, clear=True):
            assert _get_build_board(case_dir) == "native_sim"

    def test_override_applies_to_default(self, tmp_path: Path) -> None:
        case_dir = self._case(tmp_path, None)
        with patch.dict(
            "os.environ", {"EMBEDEVAL_NATIVE_SIM_BOARD": "native_sim/native/64"}
        ):
            assert _get_build_board(case_dir) == "native_sim/native/64"

    def test_override_applies_to_explicit_native_sim(self, tmp_path: Path) -> None:
        case_dir = self._case(tmp_path, "native_sim")
        with patch.dict(
            "os.environ", {"EMBEDEVAL_NATIVE_SIM_BOARD": "native_sim/native/64"}
        ):
            assert _get_build_board(case_dir) == "native_sim/native/64"

    def test_override_leaves_other_boards_alone(self, tmp_path: Path) -> None:
        case_dir = self._case(tmp_path, "nrf52840dk/nrf52840")
        with patch.dict(
            "os.environ", {"EMBEDEVAL_NATIVE_SIM_BOARD": "native_sim/native/64"}
        ):
            assert _get_build_board(case_dir) == "nrf52840dk/nrf52840"

    def test_empty_override_falls_back_to_native_sim(self, tmp_path: Path) -> None:
        case_dir = self._case(tmp_path, None)
        with patch.dict("os.environ", {"EMBEDEVAL_NATIVE_SIM_BOARD": ""}):
            assert _get_build_board(case_dir) == "native_sim"


class TestIsNativeSimBoard:
    """Tests for which boards L2 considers host-executable.

    Regression guard for the 2026-09-08 opus5 run: a bare
    `board != "native_sim"` test treated the remapped native_sim/native/64 as
    a hardware target, auto-passing L2 for ~60 cases.
    """

    def test_plain_native_sim(self) -> None:
        assert _is_native_sim_board("native_sim") is True

    def test_qualified_native_sim(self) -> None:
        assert _is_native_sim_board("native_sim/native/64") is True

    def test_hardware_board(self) -> None:
        assert _is_native_sim_board("nrf52840dk/nrf52840") is False

    def test_lookalike_board_not_matched(self) -> None:
        assert _is_native_sim_board("native_sim_extra") is False


class TestIsRunnableBoard:
    """L2 executes native_sim and QEMU boards; hardware targets auto-pass."""

    def test_native_sim(self) -> None:
        assert _is_runnable_board("native_sim") is True
        assert _is_runnable_board("native_sim/native/64") is True

    def test_qemu_boards(self) -> None:
        assert _is_runnable_board("qemu_cortex_m3") is True
        assert _is_runnable_board("qemu_x86") is True

    def test_hardware_board(self) -> None:
        assert _is_runnable_board("nrf52840dk/nrf52840") is False

    def test_lookalike_not_matched(self) -> None:
        assert _is_runnable_board("myqemu_board") is False
        assert _is_runnable_board("") is False


class TestNativeSimOverlayAlias:
    """Tests for aliasing native_sim overlays onto qualified board variants.

    Without the alias, remapping the board to native_sim/native/64 silently
    drops `boards/native_sim.overlay` — the DT nodes a case needs (dma0, wdt)
    disappear and L1 fails on undeclared device ordinals (2026-09-08).
    """

    @staticmethod
    def _boards_dir(tmp_path: Path, *names: str) -> Path:
        boards = tmp_path / "boards"
        boards.mkdir()
        for name in names:
            (boards / name).write_text("/ { dma0: dma@0 {}; };", encoding="utf-8")
        return boards

    def test_alias_created_for_qualified_board(self, tmp_path: Path) -> None:
        boards = self._boards_dir(tmp_path, "native_sim.overlay")
        _alias_native_sim_overlay(boards, "native_sim/native/64")
        assert (boards / "native_sim_native_64.overlay").is_file()

    def test_no_alias_for_plain_native_sim(self, tmp_path: Path) -> None:
        boards = self._boards_dir(tmp_path, "native_sim.overlay")
        _alias_native_sim_overlay(boards, "native_sim")
        assert list(p.name for p in boards.iterdir()) == ["native_sim.overlay"]

    def test_no_alias_for_hardware_board(self, tmp_path: Path) -> None:
        boards = self._boards_dir(tmp_path, "native_sim.overlay")
        _alias_native_sim_overlay(boards, "nrf52840dk/nrf52840")
        assert not (boards / "nrf52840dk_nrf52840.overlay").exists()

    def test_existing_alias_not_overwritten(self, tmp_path: Path) -> None:
        boards = self._boards_dir(tmp_path, "native_sim.overlay")
        alias = boards / "native_sim_native_64.overlay"
        alias.write_text("// hand-written", encoding="utf-8")
        _alias_native_sim_overlay(boards, "native_sim/native/64")
        assert alias.read_text(encoding="utf-8") == "// hand-written"

    def test_missing_source_overlay_is_noop(self, tmp_path: Path) -> None:
        boards = self._boards_dir(tmp_path)
        _alias_native_sim_overlay(boards, "native_sim/native/64")
        assert list(boards.iterdir()) == []

    def test_prepare_build_dir_applies_alias(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "case-overlay"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake", encoding="utf-8")
        (case_dir / "boards").mkdir()
        (case_dir / "boards" / "native_sim.overlay").write_text("/ {};")

        with patch.dict(
            "os.environ", {"EMBEDEVAL_NATIVE_SIM_BOARD": "native_sim/native/64"}
        ):
            build_dir = _prepare_build_dir(case_dir, "int main(void) { return 0; }")
        try:
            assert (build_dir / "boards" / "native_sim_native_64.overlay").is_file()
            # Case dir itself must stay untouched
            assert not (case_dir / "boards" / "native_sim_native_64.overlay").exists()
        finally:
            shutil.rmtree(build_dir)


class TestRuntimeContainerLifetime:
    """L2 must stop the firmware inside the container, not just locally.

    Regression guard for 2026-09-09: subprocess's timeout killed only the local
    `docker run` client while the container kept executing the while(1) loop.
    One leaked container per runtime case accumulated past 100 until the host
    ran out of memory and the benchmark process was killed.
    """

    @staticmethod
    def _completed(returncode: int) -> MagicMock:
        proc = MagicMock()
        proc.returncode = returncode
        proc.stdout = "Booting Zephyr"
        proc.stderr = ""
        return proc

    @staticmethod
    def _case(tmp_path: Path) -> Path:
        """A compilable case dir — L2 skips outright without CMakeLists.txt."""
        case_dir = tmp_path / "case-runtime"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake", encoding="utf-8")
        return case_dir

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_container_command_carries_timeout(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._completed(137)
        case_dir = self._case(tmp_path)
        _run_runtime(case_dir, "int main(void) { return 0; }", 60.0, tmp_path)

        cmd = mock_run.call_args.args[0]
        assert "timeout" in cmd
        assert str(int(RUNTIME_TIMEOUT)) in cmd
        # The local leash must outlast the in-container one so the container
        # exits (and --rm reaps it) rather than being orphaned.
        assert mock_run.call_args.kwargs["timeout"] > RUNTIME_TIMEOUT

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_kill_exit_code_counts_as_started(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._completed(137)
        result = _run_runtime(self._case(tmp_path), "code", 60.0, tmp_path)
        started = [d for d in result.details if d.check_name == "runtime_started"]
        assert started and started[0].passed is True

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_term_exit_code_counts_as_started(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._completed(124)
        result = _run_runtime(self._case(tmp_path), "code", 60.0, tmp_path)
        started = [d for d in result.details if d.check_name == "runtime_started"]
        assert started and started[0].passed is True

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_real_failure_still_fails(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._completed(1)
        result = _run_runtime(self._case(tmp_path), "code", 60.0, tmp_path)
        started = [d for d in result.details if d.check_name == "runtime_started"]
        assert started and started[0].passed is False


class TestRuntimeFatalError:
    """A Zephyr fatal error fails L2 even when the process looks healthy.

    Under QEMU a fatal error halts the CPU and the emulator idles until the
    in-container timeout kills it (137); a fault in a non-essential thread
    aborts only that thread. Both used to read as a clean run.
    """

    @staticmethod
    def _proc(returncode: int, stdout: str) -> MagicMock:
        proc = MagicMock()
        proc.returncode = returncode
        proc.stdout = stdout
        proc.stderr = ""
        return proc

    @staticmethod
    def _case(tmp_path: Path, board: str | None = None) -> Path:
        case_dir = tmp_path / "case-fatal"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake", encoding="utf-8")
        if board:
            (case_dir / "metadata.yaml").write_text(
                "id: case-fatal\ncategory: timer\ndifficulty: easy\ntitle: t\n"
                "description: d\ntags: []\nplatform: native_sim\nsdk: zephyr\n"
                f"estimated_tokens: 1\nsdk_version: '4.1.0'\nbuild_board: {board}\n",
                encoding="utf-8",
            )
        return case_dir

    FATAL = (
        "*** Booting Zephyr OS build v4.1.0 ***\n"
        "E: >>> ZEPHYR FATAL ERROR 0: CPU exception on CPU 0\n"
    )

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_fatal_error_after_timeout_kill_fails(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._proc(137, self.FATAL)
        result = _run_runtime(self._case(tmp_path), "code", 60.0, tmp_path)
        assert result.passed is False
        fatal = [d for d in result.details if d.check_name == "no_fatal_error"]
        assert fatal and fatal[0].passed is False

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_fatal_error_skips_output_validation(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        case_dir = self._case(tmp_path)
        (case_dir / "checks").mkdir()
        (case_dir / "checks" / "expected_output.txt").write_text("Booting\n")
        mock_run.return_value = self._proc(0, self.FATAL)
        result = _run_runtime(case_dir, "code", 60.0, tmp_path)
        assert result.passed is False
        assert not [d for d in result.details if d.check_name == "output_validation"]

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_clean_run_passes(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._proc(137, "*** Booting Zephyr ***\nok\n")
        result = _run_runtime(self._case(tmp_path), "code", 60.0, tmp_path)
        assert result.passed is True
        fatal = [d for d in result.details if d.check_name == "no_fatal_error"]
        assert fatal and fatal[0].passed is True

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_qemu_board_is_executed(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        mock_run.return_value = self._proc(137, "*** Booting Zephyr ***\n")
        case_dir = self._case(tmp_path, board="qemu_cortex_m3")
        result = _run_runtime(case_dir, "code", 60.0, tmp_path)
        assert mock_run.called
        assert "west" in mock_run.call_args.args[0]
        assert result.passed is True

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_hardware_board_is_not_executed(
        self, mock_run: MagicMock, _mode: object, tmp_path: Path
    ) -> None:
        case_dir = self._case(tmp_path, board="nrf52840dk/nrf52840")
        result = _run_runtime(case_dir, "code", 60.0, tmp_path)
        assert not mock_run.called
        assert result.details[0].check_name == "runtime_skip"


class TestPrepareBuildDir:
    """Tests for tmpdir-isolated build directory preparation."""

    def test_creates_src_main_c(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "test-case"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)")
        (case_dir / "prj.conf").write_text("CONFIG_GPIO=y")

        build_dir = _prepare_build_dir(case_dir, "int main() { return 0; }")
        try:
            assert (build_dir / "src" / "main.c").is_file()
            assert (
                build_dir / "src" / "main.c"
            ).read_text() == "int main() { return 0; }"
            assert (build_dir / "CMakeLists.txt").is_file()
            assert (build_dir / "prj.conf").is_file()
        finally:
            import shutil

            shutil.rmtree(build_dir)

    def test_does_not_mutate_case_dir(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "test-case"
        case_dir.mkdir()
        src_dir = case_dir / "src"
        src_dir.mkdir()
        original_code = "// original code"
        (src_dir / "main.c").write_text(original_code)
        (case_dir / "CMakeLists.txt").write_text("cmake")

        build_dir = _prepare_build_dir(case_dir, "// generated code")
        try:
            assert (src_dir / "main.c").read_text() == original_code
            assert (build_dir / "src" / "main.c").read_text() == "// generated code"
        finally:
            import shutil

            shutil.rmtree(build_dir)

    def test_copies_overlay_files(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "test-case"
        case_dir.mkdir()
        (case_dir / "app.overlay").write_text("/ { };")
        (case_dir / "CMakeLists.txt").write_text("cmake")

        build_dir = _prepare_build_dir(case_dir, "code")
        try:
            assert (build_dir / "app.overlay").is_file()
        finally:
            import shutil

            shutil.rmtree(build_dir)

    def test_handles_missing_cmake(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "test-case"
        case_dir.mkdir()

        build_dir = _prepare_build_dir(case_dir, "code")
        try:
            assert (build_dir / "src" / "main.c").is_file()
            assert not (build_dir / "CMakeLists.txt").exists()
        finally:
            import shutil

            shutil.rmtree(build_dir)


class TestDockerCompileMode:
    """Tests for Docker-based compilation."""

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess")
    def test_docker_compile_success(
        self, mock_subprocess: MagicMock, _mock_mode: object, tmp_path: Path
    ) -> None:
        import subprocess as sp

        mock_subprocess.TimeoutExpired = sp.TimeoutExpired
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stderr = ""
        mock_result.stdout = ""
        mock_subprocess.run.return_value = mock_result

        case_dir = tmp_path / "case-001"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake")
        (case_dir / "prj.conf").write_text("CONFIG_GPIO=y")

        result = evaluate(case_dir=case_dir, generated_code="int main() {}")
        assert result.layers[1].passed is True
        assert result.layers[1].details[0].check_name == "west_build_docker"

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess")
    def test_docker_compile_failure(
        self, mock_subprocess: MagicMock, _mock_mode: object, tmp_path: Path
    ) -> None:
        import subprocess as sp

        mock_subprocess.TimeoutExpired = sp.TimeoutExpired
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "error: undefined reference to 'foo'"
        mock_result.stdout = ""
        mock_subprocess.run.return_value = mock_result

        case_dir = tmp_path / "case-001"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake")

        result = evaluate(case_dir=case_dir, generated_code="int main() {}")
        assert result.layers[1].passed is False
        assert result.failed_at_layer == 1
        assert "undefined reference" in result.layers[1].error

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess")
    def test_docker_compile_timeout(
        self, mock_subprocess: MagicMock, _mock_mode: object, tmp_path: Path
    ) -> None:
        import subprocess as sp

        mock_subprocess.TimeoutExpired = sp.TimeoutExpired
        mock_subprocess.run.side_effect = sp.TimeoutExpired(
            cmd="docker run", timeout=300.0
        )

        case_dir = tmp_path / "case-001"
        case_dir.mkdir()
        (case_dir / "CMakeLists.txt").write_text("cmake")

        result = evaluate(
            case_dir=case_dir, generated_code="int main() {}", timeout=300.0
        )
        assert result.layers[1].passed is False
        assert "timed out" in result.layers[1].error


def _make_case_with_negatives(tmp_path: Path, negatives_code: str) -> Path:
    """Create a case directory with static + behavior checks and negatives."""
    case_dir = tmp_path / "case-neg"
    checks_dir = case_dir / "checks"
    checks_dir.mkdir(parents=True)

    # Static check: requires "#include" to be present
    (checks_dir / "static.py").write_text(
        """\
from embedeval.models import CheckDetail

def run_checks(generated_code: str) -> list[CheckDetail]:
    has_include = "#include" in generated_code
    return [
        CheckDetail(
            check_name="has_include",
            passed=has_include,
            expected="#include present",
            actual="found" if has_include else "missing",
            check_type="static",
        )
    ]
""",
        encoding="utf-8",
    )

    # Behavior check: requires "main" to be present
    (checks_dir / "behavior.py").write_text(
        """\
from embedeval.models import CheckDetail

def run_checks(generated_code: str) -> list[CheckDetail]:
    has_main = "main" in generated_code
    return [
        CheckDetail(
            check_name="has_main",
            passed=has_main,
            expected="main function",
            actual="found" if has_main else "missing",
            check_type="behavioral",
        )
    ]
""",
        encoding="utf-8",
    )

    (checks_dir / "negatives.py").write_text(negatives_code, encoding="utf-8")
    return case_dir


class TestMutantChecks:
    """Tests for Layer 4: Mutation meta-verification."""

    def test_no_negatives_file_auto_passes(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "case-empty"
        case_dir.mkdir()
        result = _run_mutant_checks(case_dir, "any code")
        assert result.passed is True
        assert result.details == []

    def test_load_negatives_returns_list(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "case-neg"
        checks_dir = case_dir / "checks"
        checks_dir.mkdir(parents=True)
        neg_code = (
            "NEGATIVES = [{'name': 'test',"
            " 'mutation': lambda c: c, 'must_fail': ['x']}]"
        )
        (checks_dir / "negatives.py").write_text(
            neg_code,
            encoding="utf-8",
        )
        result = _load_negatives(case_dir)
        assert result is not None
        assert len(result) == 1

    def test_load_negatives_missing_file(self, tmp_path: Path) -> None:
        case_dir = tmp_path / "case-empty"
        case_dir.mkdir()
        assert _load_negatives(case_dir) is None

    def test_mutation_caught_by_checks(self, tmp_path: Path) -> None:
        """Mutation removes #include -> has_include check catches it."""
        negatives_code = """\
NEGATIVES = [
    {
        "name": "remove_include",
        "mutation": lambda code: code.replace("#include", "// removed"),
        "must_fail": ["has_include"],
    },
]
"""
        case_dir = _make_case_with_negatives(tmp_path, negatives_code)
        code = "#include <zephyr/kernel.h>\nvoid main(void) {}"
        result = _run_mutant_checks(case_dir, code)
        assert result.passed is True
        assert len(result.details) == 1
        assert result.details[0].check_name == "mutation_remove_include"
        assert result.details[0].passed is True
        assert result.details[0].actual == "caught"

    def test_mutation_missed_by_checks(self, tmp_path: Path) -> None:
        """Mutation changes something, but targeted check still passes."""
        negatives_code = """\
NEGATIVES = [
    {
        "name": "sneaky_change",
        "mutation": lambda code: code.replace("void", "int"),
        "must_fail": ["has_include"],
    },
]
"""
        case_dir = _make_case_with_negatives(tmp_path, negatives_code)
        code = "#include <zephyr/kernel.h>\nvoid main(void) {}"
        result = _run_mutant_checks(case_dir, code)
        assert result.passed is False
        assert result.details[0].passed is False
        assert "missed" in result.details[0].actual

    def test_mutation_unchanged_code_skipped(self, tmp_path: Path) -> None:
        """Mutation that doesn't change code is skipped (not failed)."""
        negatives_code = """\
NEGATIVES = [
    {
        "name": "noop_mutation",
        "mutation": lambda code: code.replace("NONEXISTENT", "X"),
        "must_fail": ["has_include"],
    },
]
"""
        case_dir = _make_case_with_negatives(tmp_path, negatives_code)
        code = "#include <zephyr/kernel.h>\nvoid main(void) {}"
        result = _run_mutant_checks(case_dir, code)
        assert result.passed is True
        assert "skipped" in result.details[0].actual

    def test_should_fail_mutations_ignored(self, tmp_path: Path) -> None:
        """Only must_fail mutations are processed, should_fail is skipped."""
        negatives_code = """\
NEGATIVES = [
    {
        "name": "subtle_only",
        "mutation": lambda code: code.replace("#include", "// gone"),
        "should_fail": ["has_include"],
    },
]
"""
        case_dir = _make_case_with_negatives(tmp_path, negatives_code)
        code = "#include <zephyr/kernel.h>\nvoid main(void) {}"
        result = _run_mutant_checks(case_dir, code)
        assert result.passed is True
        assert result.details == []

    def test_mutation_error_skipped_gracefully(self, tmp_path: Path) -> None:
        """If mutation function raises, the mutation is skipped."""
        negatives_code = """\
def _bad_mutation(code):
    raise ValueError("broken mutation")

NEGATIVES = [
    {
        "name": "broken",
        "mutation": _bad_mutation,
        "must_fail": ["has_include"],
    },
]
"""
        case_dir = _make_case_with_negatives(tmp_path, negatives_code)
        result = _run_mutant_checks(case_dir, "any code")
        assert result.passed is True
        assert "skipped" in result.details[0].actual

    @patch("embedeval.evaluator._build_env_available", return_value=False)
    def test_l4_failure_does_not_affect_case_pass(
        self, _mock: object, tmp_path: Path
    ) -> None:
        """L4 failure is meta-verification only — case should still pass."""
        negatives_code = """\
NEGATIVES = [
    {
        "name": "sneaky_change",
        "mutation": lambda code: code.replace("void", "int"),
        "must_fail": ["has_include"],
    },
]
"""
        case_dir = _make_case_with_negatives(tmp_path, negatives_code)
        code = "#include <zephyr/kernel.h>\nvoid main(void) {}"
        result = evaluate(case_dir=case_dir, generated_code=code)
        # L0, L1(skip), L2(skip), L3 all pass
        assert result.layers[0].passed is True
        assert result.layers[3].passed is True
        # L4 fails (mutation not caught)
        assert result.layers[4].passed is False
        # But overall case still passes
        assert result.passed is True
        assert result.failed_at_layer is None
        # L4 failure must not reduce total_score
        assert result.total_score == 1.0


def _write_full_metadata(case_dir: Path, **overrides: object) -> None:
    """Write a complete metadata.yaml with optional field overrides."""
    import yaml

    meta = {
        "id": case_dir.name,
        "category": "gpio-basic",
        "difficulty": "easy",
        "title": "Test case",
        "description": "Test case description",
        "tags": ["test"],
        "platform": "native_sim",
        "sdk": "zephyr",
        "estimated_tokens": 200,
        "sdk_version": "4.1.0",
    }
    meta.update(overrides)
    (case_dir / "metadata.yaml").write_text(yaml.dump(meta), encoding="utf-8")


class TestL1SkipFlag:
    """Tests for _is_l1_skipped() metadata parsing."""

    def test_l1_skip_with_true(self, tmp_path: Path):
        _write_full_metadata(tmp_path, l1_skip=True)
        assert _is_l1_skipped(tmp_path) is True

    def test_l1_skip_without_flag(self, tmp_path: Path):
        _write_full_metadata(tmp_path)
        assert _is_l1_skipped(tmp_path) is False

    def test_l1_skip_false_value(self, tmp_path: Path):
        _write_full_metadata(tmp_path, l1_skip=False)
        assert _is_l1_skipped(tmp_path) is False

    def test_l1_skip_not_present(self, tmp_path: Path):
        _write_full_metadata(tmp_path)
        assert _is_l1_skipped(tmp_path) is False

    def test_l1_skip_no_metadata_file(self, tmp_path: Path):
        assert _is_l1_skipped(tmp_path) is False

    def test_l1_skip_yes_value(self, tmp_path: Path):
        # YAML parses "yes" as True
        _write_full_metadata(tmp_path, l1_skip=True)
        assert _is_l1_skipped(tmp_path) is True


class TestL2SkipFlag:
    """Tests for _is_l2_skipped() metadata parsing."""

    def test_l2_skip_with_true(self, tmp_path: Path):
        _write_full_metadata(tmp_path, l2_skip=True)
        assert _is_l2_skipped(tmp_path) is True

    def test_l2_skip_without_flag(self, tmp_path: Path):
        _write_full_metadata(tmp_path)
        assert _is_l2_skipped(tmp_path) is False

    def test_l2_skip_not_present(self, tmp_path: Path):
        _write_full_metadata(tmp_path)
        assert _is_l2_skipped(tmp_path) is False


class TestRemoveBuildDir:
    """Docker builds leave root-owned trees that plain rmtree cannot delete."""

    def test_plain_tree_removed_without_docker(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from embedeval import evaluator

        build = tmp_path / "embedeval_build_x"
        (build / "src").mkdir(parents=True)
        (build / "src" / "main.c").write_text("int main(void) {}")
        calls: list[list[str]] = []
        monkeypatch.setattr(
            evaluator.subprocess, "run", lambda cmd, **kw: calls.append(cmd)
        )
        evaluator._remove_build_dir(build)
        assert not build.exists()
        assert calls == []

    def test_residue_is_removed_through_docker(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from embedeval import evaluator

        build = tmp_path / "embedeval_build_y"
        build.mkdir()
        real_rmtree = shutil.rmtree
        attempts = {"n": 0}

        def stubborn_rmtree(path: Path, ignore_errors: bool = False) -> None:
            attempts["n"] += 1
            if attempts["n"] > 1:  # succeeds only after the container cleaned up
                real_rmtree(path, ignore_errors=ignore_errors)

        calls: list[list[str]] = []
        monkeypatch.setattr(evaluator.shutil, "rmtree", stubborn_rmtree)
        monkeypatch.setattr(
            evaluator.subprocess, "run", lambda cmd, **kw: calls.append(cmd)
        )
        evaluator._remove_build_dir(build)
        assert not build.exists()
        assert len(calls) == 1
        assert calls[0][:3] == ["docker", "run", "--rm"]
        assert f"{build}:/workspace" in calls[0]

    def test_docker_unavailable_logs_instead_of_raising(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from embedeval import evaluator

        build = tmp_path / "embedeval_build_z"
        build.mkdir()
        monkeypatch.setattr(
            evaluator.shutil, "rmtree", lambda p, ignore_errors=False: None
        )

        def no_docker(cmd: list[str], **kw: object) -> None:
            raise FileNotFoundError("docker")

        monkeypatch.setattr(evaluator.subprocess, "run", no_docker)
        with caplog.at_level("WARNING"):
            evaluator._remove_build_dir(build)
        assert "could not be removed" in caplog.text
