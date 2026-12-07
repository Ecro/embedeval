"""Tests for the devicetree overlay gate (stage 2c/2d of the coverage audit).

Log excerpts are copied from real ``west build --cmake-only`` runs in the
benchmark image (Zephyr 4.1.0).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from embedeval import evaluator
from embedeval.devicetree_check import (
    DevicetreeDiagnostics,
    judge_devicetree,
    parse_devicetree_log,
)
from embedeval.evaluator import _run_compile_gate, _run_runtime, evaluate
from embedeval.models import DevicetreeCheckSpec, VerificationLevel
from embedeval.verification import classify_case

PREFIX = (
    "-- Found BOARD.dts: /opt/zephyrproject/zephyr/boards/nordic/nrf52840dk/"
    "nrf52840dk_nrf52840.dts\n"
    "-- Found devicetree overlay: /workspace/app.overlay\n"
)
OK_LOG = (
    PREFIX + "-- Generated zephyr.dts: /tmp/b/zephyr/zephyr.dts\n"
    "-- Generated pickled edt: /tmp/b/zephyr/edt.pickle\n"
    "-- Generated devicetree_generated.h: /tmp/b/zephyr/include/generated/"
    "zephyr/devicetree_generated.h\n"
    "Parsing /opt/zephyrproject/zephyr/Kconfig\n"
)
SYNTAX_LOG = (
    PREFIX + "devicetree error: /workspace/app.overlay:3 (column 1): parse error: "
    "expected ';' or ','\n"
    "CMake Error at /opt/zephyrproject/zephyr/cmake/modules/dts.cmake:303 "
    "(execute_process):\n"
    "-- Configuring incomplete, errors occurred!\n"
)
BINDING_LOG = (
    PREFIX + "devicetree error: 'int-gpios' appears in /soc/i2c@40003000/bme280@76 "
    "in /tmp/b/zephyr/zephyr.dts.pre, but is not declared in 'properties:' in "
    "/opt/zephyrproject/zephyr/dts/bindings/sensor/bosch,bme280-i2c.yaml\n"
    "CMake Error at /opt/zephyrproject/zephyr/cmake/modules/dts.cmake:303 "
    "(execute_process):\n"
)
LABEL_LOG = (
    PREFIX + "devicetree error: Label 'flash0' appears on "
    "/soc/flash-controller@4001e000/flash@0 and on /soc/spi@40003000/w25q128@0\n"
)
PINCTRL_LOG = (
    PREFIX + "devicetree error: pinctrl-names property in /soc/uart@40002000 in "
    "/opt/zephyrproject/zephyr/misc/empty_file.c has 1 strings, expected 2 strings\n"
)


class TestParse:
    def test_success(self) -> None:
        diag = parse_devicetree_log(OK_LOG)
        assert diag.done
        assert diag.errors == []
        assert judge_devicetree(diag) == []

    def test_syntax_error_names_the_overlay(self) -> None:
        diag = parse_devicetree_log(SYNTAX_LOG)
        assert not diag.done
        assert diag.errors == ["overlay:3 (column 1): parse error: expected ';' or ','"]

    def test_binding_violation(self) -> None:
        problems = judge_devicetree(parse_devicetree_log(BINDING_LOG))
        assert len(problems) == 1
        assert "'int-gpios'" in problems[0]
        assert "merged devicetree" in problems[0]  # build path hidden

    @pytest.mark.parametrize("log", [LABEL_LOG, PINCTRL_LOG])
    def test_other_edtlib_errors(self, log: str) -> None:
        assert judge_devicetree(parse_devicetree_log(log))

    def test_never_generated_fails(self) -> None:
        # e.g. the docker run itself failed, or the board name was unknown
        problems = judge_devicetree(parse_devicetree_log("docker: error\n"))
        assert problems == [
            "devicetree was never generated (configure failed before it)"
        ]

    def test_empty_log(self) -> None:
        assert judge_devicetree(DevicetreeDiagnostics()) != []

    def test_error_after_generation_still_fails(self) -> None:
        # Errors win even if a marker is present (defensive: never pass on error).
        assert judge_devicetree(parse_devicetree_log(OK_LOG + LABEL_LOG))


def _dt_case(root: Path, *, extra: str = "") -> Path:
    case = root / "zephyr" / "device-tree-901"
    (case / "checks").mkdir(parents=True)
    (case / "metadata.yaml").write_text(
        "id: device-tree-901\ncategory: device-tree\ndifficulty: easy\ntitle: t\n"
        "description: d\ntags: []\nplatform: native_sim\nsdk: zephyr\n"
        "estimated_tokens: 100\nsdk_version: 4.1.0\n"
        "devicetree_check:\n  board: nucleo_g474re\n" + extra
    )
    return case


@pytest.fixture
def docker_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDEVAL_ENABLE_BUILD", "docker")


OVERLAY = '&usart1 {\n\tstatus = "okay";\n};\n'


class TestDevicetreeGate:
    def test_build_disabled_skips(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.delenv("EMBEDEVAL_ENABLE_BUILD", raising=False)
        result = _run_compile_gate(_dt_case(tmp_path), OVERLAY, 60)
        assert result.passed
        assert result.details[0].actual.startswith("skipped")

    def test_valid_overlay_passes(self, tmp_path, monkeypatch, docker_mode) -> None:
        def fake(workspace, board, app_dir, extra, timeout):
            assert (workspace / "app.overlay").read_text() == OVERLAY
            assert (workspace / "prj.conf").read_text() == ""
            assert board == "nucleo_g474re"
            assert app_dir == "/workspace"
            return OK_LOG

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", fake)
        result = _run_compile_gate(_dt_case(tmp_path), OVERLAY, 60)
        assert result.passed
        assert result.details[0].check_name == "devicetree_overlay_valid"

    def test_binding_error_fails(self, tmp_path, monkeypatch, docker_mode) -> None:
        monkeypatch.setattr(
            evaluator, "_configure_fragment_docker", lambda *a: BINDING_LOG
        )
        result = _run_compile_gate(_dt_case(tmp_path), OVERLAY, 60)
        assert not result.passed
        assert "int-gpios" in (result.error or "")

    def test_timeout_fails(self, tmp_path, monkeypatch, docker_mode) -> None:
        def boom(*a):
            raise subprocess.TimeoutExpired(cmd="docker", timeout=1)

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", boom)
        result = _run_compile_gate(_dt_case(tmp_path), OVERLAY, 1)
        assert not result.passed
        assert "timed out" in (result.error or "")

    def test_l1_skip_still_wins(self, tmp_path, monkeypatch, docker_mode) -> None:
        def fail(*a):
            raise AssertionError("must not configure an l1_skip case")

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", fail)
        case = _dt_case(tmp_path, extra="l1_skip: true\n")
        assert _run_compile_gate(case, OVERLAY, 60).passed


class TestDevicetreeRuntimeAndLevel:
    def test_runtime_skips_overlay(self, tmp_path: Path) -> None:
        result = _run_runtime(_dt_case(tmp_path), OVERLAY, 10)
        assert result.passed
        assert "configuration fragment" in result.details[0].actual

    def test_level_is_compile_only(self, tmp_path: Path) -> None:
        assert classify_case(_dt_case(tmp_path)) is VerificationLevel.COMPILE_ONLY

    def test_level_with_l1_skip(self, tmp_path: Path) -> None:
        case = _dt_case(tmp_path, extra="l1_skip: true\n")
        assert classify_case(case) is VerificationLevel.L1_SKIPPED

    def test_board_is_required(self) -> None:
        # Node labels are board-specific: a spec without a board is meaningless.
        with pytest.raises(ValidationError):
            DevicetreeCheckSpec()  # type: ignore[call-arg]

    def test_evaluate_fails_at_l1(self, tmp_path, monkeypatch, docker_mode) -> None:
        monkeypatch.setattr(
            evaluator, "_configure_fragment_docker", lambda *a: LABEL_LOG
        )
        result = evaluate(_dt_case(tmp_path), OVERLAY)
        assert result.failed_at_layer == 1
        assert result.verification_level is VerificationLevel.COMPILE_ONLY
