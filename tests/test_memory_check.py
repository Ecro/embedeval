"""AddressSanitizer in executed native_sim cases (L1 build, L2 verdict)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from embedeval.evaluator import _memory_checked, _prepare_build_dir, _run_runtime

# From a real run of can-bus-004's reference with `<=` in place of `<`.
ASAN_LOG = """\
==8944==ERROR: AddressSanitizer: global-buffer-overflow on address 0x0810e0e0
SUMMARY: AddressSanitizer: global-buffer-overflow /workspace/src/main.c:127 in f
"""


def _case(root: Path, **extra: object) -> Path:
    case = root / "zephyr" / "case-001"
    case.mkdir(parents=True)
    meta = {
        "id": "case-001",
        "category": "threading",
        "difficulty": "easy",
        "title": "t",
        "description": "d",
        "tags": [],
        "platform": "native_sim",
        "sdk": "zephyr",
        "estimated_tokens": 1,
        "sdk_version": "4.1.0",
        **extra,
    }
    (case / "metadata.yaml").write_text(yaml.dump(meta), encoding="utf-8")
    (case / "CMakeLists.txt").write_text("project(app)\n", encoding="utf-8")
    (case / "prj.conf").write_text("CONFIG_GPIO=y", encoding="utf-8")
    return case


def _proc(code: int, out: str) -> MagicMock:
    return MagicMock(returncode=code, stdout=out, stderr="")


@pytest.fixture(autouse=True)
def _no_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EMBEDEVAL_ASAN", raising=False)
    monkeypatch.delenv("EMBEDEVAL_NATIVE_SIM_BOARD", raising=False)


class TestBuild:
    def test_native_sim_case_is_built_with_asan(self, tmp_path: Path) -> None:
        build = _prepare_build_dir(_case(tmp_path), "int main(void) { return 0; }")
        conf = (build / "prj.conf").read_text(encoding="utf-8").splitlines()
        assert conf[0] == "CONFIG_GPIO=y" and conf[-1] == "CONFIG_ASAN=y"

    @pytest.mark.parametrize(
        "extra",
        [
            {"build_board": "nrf52840dk/nrf52840"},
            {"build_board": "qemu_x86"},
            {"l2_skip": True},
            {"memory_check": False},
        ],
    )
    def test_other_cases_are_not(
        self, tmp_path: Path, extra: dict[str, object]
    ) -> None:
        case = _case(tmp_path, **extra)
        assert not _memory_checked(case)
        conf = (_prepare_build_dir(case, "x") / "prj.conf").read_text(encoding="utf-8")
        assert "ASAN" not in conf

    def test_switched_off_by_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EMBEDEVAL_ASAN", "0")
        assert not _memory_checked(_case(tmp_path))

    def test_case_without_metadata(self, tmp_path: Path) -> None:
        assert not _memory_checked(tmp_path)


@patch("embedeval.evaluator._get_build_mode", return_value="docker")
@patch("embedeval.evaluator.subprocess.run")
class TestVerdict:
    def test_report_fails_and_is_named(
        self, run: MagicMock, _m: object, tmp_path: Path
    ) -> None:
        run.return_value = _proc(1, ASAN_LOG)
        result = _run_runtime(_case(tmp_path), "code", 60.0, tmp_path)
        check = {d.check_name: d for d in result.details}["no_memory_error"]
        assert not result.passed and not check.passed
        assert "main.c:127" in (check.actual or "")

    def test_report_from_a_run_that_timed_out(
        self, run: MagicMock, _m: object, tmp_path: Path
    ) -> None:
        run.return_value = _proc(137, ASAN_LOG)
        assert not _run_runtime(_case(tmp_path), "code", 60.0, tmp_path).passed

    def test_clean_run_passes(self, run: MagicMock, _m: object, tmp_path: Path) -> None:
        run.return_value = _proc(137, "tick\n")
        result = _run_runtime(_case(tmp_path), "code", 60.0, tmp_path)
        assert result.passed
        assert "no_memory_error" in {d.check_name for d in result.details}
