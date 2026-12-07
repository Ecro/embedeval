"""Tests for the hidden Ztest harness (stage 3 of the coverage audit).

Log excerpts are copied from a real Ztest run on native_sim in the benchmark
image (Zephyr 4.1.0).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from embedeval.evaluator import _prepare_build_dir, _remove_build_dir, _run_runtime
from embedeval.models import EXECUTED_LEVELS, VerificationLevel
from embedeval.verification import classify_case
from embedeval.ztest_harness import (
    APP_MAIN,
    BUILD_SUBDIR,
    has_hidden_tests,
    install_harness,
    judge_ztest,
    parse_ztest_log,
)

PASS_LOG = """\
*** Booting Zephyr OS build v4.1.0 ***
Running TESTSUITE hidden
===================================================================
START - test_add
 PASS - test_add in 0.000 seconds
===================================================================
TESTSUITE hidden succeeded

------ TESTSUITE SUMMARY START ------

SUITE PASS - 100.00% [hidden]: pass = 1, fail = 0, skip = 0, total = 1 duration = 0.000 seconds
 - PASS - [hidden.test_add] duration = 0.000 seconds

------ TESTSUITE SUMMARY END ------

===================================================================
PROJECT EXECUTION SUCCESSFUL
"""  # noqa: E501

FAIL_LOG = """\
*** Booting Zephyr OS build v4.1.0 ***
Running TESTSUITE hidden
===================================================================
START - test_add
 PASS - test_add in 0.000 seconds
===================================================================
START - test_fail

    Assertion failed at CMAKE_SOURCE_DIR/tests/test_hidden.c:4: hidden_test_fail: (add(2, 2) not equal to 5)
deliberate
 FAIL - test_fail in 0.000 seconds
===================================================================
TESTSUITE hidden failed.

------ TESTSUITE SUMMARY START ------

SUITE FAIL -  50.00% [hidden]: pass = 1, fail = 1, skip = 0, total = 2 duration = 0.000 seconds
 - PASS - [hidden.test_add] duration = 0.000 seconds
 - FAIL - [hidden.test_fail] duration = 0.000 seconds

------ TESTSUITE SUMMARY END ------

===================================================================
PROJECT EXECUTION FAILED
"""  # noqa: E501


class TestParseAndJudge:
    def test_success(self) -> None:
        diag = parse_ztest_log(PASS_LOG)
        assert diag.succeeded and diag.passed_suites == ["hidden"]
        assert judge_ztest(diag) == []

    def test_failure_names_test_and_assertion(self) -> None:
        problems = judge_ztest(parse_ztest_log(FAIL_LOG))
        assert "failed: hidden.test_fail" in problems
        assert any("add(2, 2) not equal to 5" in p for p in problems)

    def test_no_summary_is_a_failure(self) -> None:
        # e.g. the firmware hung before Ztest finished and the timeout fired
        log = "*** Booting Zephyr OS build v4.1.0 ***\nRunning TESTSUITE hidden\n"
        assert judge_ztest(parse_ztest_log(log)) == [
            "hidden tests did not finish (no Ztest summary before the timeout)"
        ]

    def test_empty_log(self) -> None:
        assert judge_ztest(parse_ztest_log("")) != []

    def test_marker_without_suite_line_is_not_enough(self) -> None:
        # A submission printing the marker itself must not pass.
        assert judge_ztest(parse_ztest_log("PROJECT EXECUTION SUCCESSFUL\n"))

    def test_failure_wins_over_success_marker(self) -> None:
        assert judge_ztest(parse_ztest_log(PASS_LOG + FAIL_LOG))


def _case(root: Path, *, tests: bool = True, board: str | None = None) -> Path:
    case = root / "zephyr" / "threading-901"
    (case / "checks").mkdir(parents=True)
    (case / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.20.0)\n"
        "find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})\n"
        "project(t)\ntarget_sources(app PRIVATE src/main.c)\n"
    )
    (case / "prj.conf").write_text("CONFIG_PRINTK=y\n")
    (case / "metadata.yaml").write_text(
        "id: threading-901\ncategory: threading\ndifficulty: easy\ntitle: t\n"
        "description: d\ntags: []\nplatform: native_sim\nsdk: zephyr\n"
        "estimated_tokens: 1\nsdk_version: '4.1.0'\n"
        + (f"build_board: {board}\n" if board else "")
    )
    if tests:
        hidden = case / "checks" / "ztest"
        hidden.mkdir()
        (hidden / "test_hidden.c").write_text("#include <zephyr/ztest.h>\n")
        (hidden / "ztest.conf").write_text("CONFIG_ZTEST_STACK_SIZE=2048\n")
    return case


class TestInstall:
    def test_build_tree_gets_suite_and_main_rename(self, tmp_path: Path) -> None:
        build = _prepare_build_dir(_case(tmp_path), "int main(void){return 0;}\n")
        try:
            hidden = build / BUILD_SUBDIR
            assert (hidden / "test_hidden.c").is_file()
            assert (hidden / "embedeval_harness.h").is_file()
            source = (hidden / "embedeval_harness.c").read_text()
            # main() run to completion, its return value kept for the suite
            assert "int embedeval_run_app_main(k_timeout_t timeout, int *ret)" in source
            assert "embedeval_app_main_ret = embedeval_app_main();" in source
            assert not (hidden / "ztest.conf").exists()  # merged, not copied
            cmake = (build / "CMakeLists.txt").read_text()
            assert f"main={APP_MAIN}" in cmake
            assert "EMBEDEVAL_HIDDEN_SOURCES" in cmake
            conf = (build / "prj.conf").read_text()
            assert conf.startswith("CONFIG_PRINTK=y\n")
            assert "CONFIG_ZTEST=y" in conf
            assert "CONFIG_ZTEST_STACK_SIZE=2048" in conf
            # the model's code is untouched; only the build renames main
            assert (build / "src" / "main.c").read_text().startswith("int main")
        finally:
            _remove_build_dir(build)

    def test_case_without_suite_is_unchanged(self, tmp_path: Path) -> None:
        build = _prepare_build_dir(_case(tmp_path, tests=False), "int main;\n")
        try:
            assert not (build / BUILD_SUBDIR).exists()
            assert "ZTEST" not in (build / "prj.conf").read_text()
        finally:
            _remove_build_dir(build)

    def test_install_without_suite_raises(self, tmp_path: Path) -> None:
        case = _case(tmp_path, tests=False)
        with pytest.raises(ValueError):
            install_harness(case, tmp_path)

    def test_install_before_prepare_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            install_harness(_case(tmp_path), tmp_path / "empty")

    def test_header_only_dir_has_no_tests(self, tmp_path: Path) -> None:
        case = _case(tmp_path, tests=False)
        (case / "checks" / "ztest").mkdir()
        (case / "checks" / "ztest" / "x.h").write_text("")
        assert not has_hidden_tests(case)


def _proc(returncode: int, stdout: str) -> MagicMock:
    proc = MagicMock()
    proc.returncode = returncode
    proc.stdout = stdout
    proc.stderr = ""
    return proc


class TestRuntime:
    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_passing_suite(self, run: MagicMock, _m: object, tmp_path: Path) -> None:
        run.return_value = _proc(0, PASS_LOG)
        result = _run_runtime(_case(tmp_path), "code", 60.0, tmp_path)
        assert result.passed
        hidden = [d for d in result.details if d.check_name == "hidden_tests"]
        assert hidden and hidden[0].passed

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_failing_suite(self, run: MagicMock, _m: object, tmp_path: Path) -> None:
        run.return_value = _proc(1, FAIL_LOG)
        result = _run_runtime(_case(tmp_path), "code", 60.0, tmp_path)
        assert not result.passed
        started = [d for d in result.details if d.check_name == "runtime_started"]
        assert started[0].passed  # exit 1 is Ztest's verdict, not a crash
        hidden = [d for d in result.details if d.check_name == "hidden_tests"][0]
        assert "hidden.test_fail" in hidden.actual

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_timeout_before_summary(
        self, run: MagicMock, _m: object, tmp_path: Path
    ) -> None:
        run.return_value = _proc(137, "*** Booting Zephyr OS build v4.1.0 ***\n")
        result = _run_runtime(_case(tmp_path), "code", 60.0, tmp_path)
        assert not result.passed

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_fatal_error_fails_even_after_success(
        self, run: MagicMock, _m: object, tmp_path: Path
    ) -> None:
        log = PASS_LOG + "E: >>> ZEPHYR FATAL ERROR 0: CPU exception on CPU 0\n"
        run.return_value = _proc(0, log)
        assert not _run_runtime(_case(tmp_path), "code", 60.0, tmp_path).passed

    @patch("embedeval.evaluator._get_build_mode", return_value="docker")
    @patch("embedeval.evaluator.subprocess.run")
    def test_exit_1_without_suite_still_fails_start(
        self, run: MagicMock, _m: object, tmp_path: Path
    ) -> None:
        run.return_value = _proc(1, "boom\n")
        result = _run_runtime(_case(tmp_path, tests=False), "c", 60.0, tmp_path)
        assert not result.passed


class TestLevel:
    def test_suite_is_level_f(self, tmp_path: Path) -> None:
        level = classify_case(_case(tmp_path))
        assert level is VerificationLevel.EXECUTED_TESTS
        assert level in EXECUTED_LEVELS

    def test_suite_on_hardware_board_is_compile_only(self, tmp_path: Path) -> None:
        case = _case(tmp_path, board="nrf52840dk/nrf52840")
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_suite_beats_expected_output(self, tmp_path: Path) -> None:
        case = _case(tmp_path)
        (case / "checks" / "expected_output.txt").write_text("x\n")
        assert classify_case(case) is VerificationLevel.EXECUTED_TESTS
