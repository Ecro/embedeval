"""Grade runtime behaviour with hidden Ztest assertions (stage 3 of the audit).

Until 2026-12, L2 graded a run by its stdout: ``checks/expected_output.txt``
held words the firmware had to print. The words came from the reference's own
``printk`` strings, so correct firmware failed for printing ``HMAC OK`` where
the reference printed ``HMAC OK:``, and wrong firmware passed by printing the
right word (``DMA transfer`` matched ``DMA transfer timed out``). Removing the
unquoted words left most executed cases proving only that nothing crashed.

A case with a ``checks/ztest/`` directory is graded instead by a hidden Ztest
suite linked into the model's own firmware:

* The prompt names an interface (functions to implement, or a hook the code
  must call). The suite calls that interface and asserts on results, so the
  grade depends on behaviour, not wording, and the model never sees the
  assertions.
* The model's ``main()`` is renamed ``embedeval_app_main()`` for the build,
  because Ztest supplies ``main``. Statically defined threads still start on
  their own; a suite that needs ``main()``'s setup calls
  ``embedeval_start_app_main()`` from ``embedeval_harness.h``, and a suite for
  a program that does its job and returns calls ``embedeval_run_app_main()``,
  then checks ``main()``'s return value and the state it left (flash, files,
  settings) itself. Such a suite needs no interface beyond ``main()``, so the
  prompt does not change.
* L2 passes only if Ztest reports every suite passed. A run that times out
  before the summary, or that hits a Zephyr fatal error, fails.

The suites build into the same tree as L1, so a submission that does not
provide the interface fails to compile or link: that is the contract broken,
and it is graded at L1.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

HIDDEN_DIR = Path("checks") / "ztest"
# Copied next to src/ in the build tree; never under src/ so case CMakeLists
# that glob src/*.c do not pick the suite up twice.
BUILD_SUBDIR = "embedeval_hidden"
EXTRA_CONF = "ztest.conf"
APP_MAIN = "embedeval_app_main"

SUCCESS_MARKER = "PROJECT EXECUTION SUCCESSFUL"
FAILURE_MARKER = "PROJECT EXECUTION FAILED"
_SUITE_RE = re.compile(r"^SUITE (PASS|FAIL|SKIP)\s+-.*\[(\w+)\]", re.MULTILINE)
_TEST_FAIL_RE = re.compile(r"^\s*- FAIL - \[([\w.]+)\]", re.MULTILINE)
_ASSERT_RE = re.compile(
    r"^\s*Assertion failed at \S+?:(\d+): (\w+): (.*)$", re.MULTILINE
)

HARNESS_HEADER = """\
/* embedeval hidden-test harness helpers (generated; not shown to the model). */
#ifndef EMBEDEVAL_HARNESS_H
#define EMBEDEVAL_HARNESS_H

#include <zephyr/kernel.h>

/* The submission's main(), renamed for the test build. */
int embedeval_app_main(void);

#define EMBEDEVAL_APP_MAIN_STACK 4096

/*
 * Run the submission's main() in its own thread, for suites that need the
 * setup main() performs. Returns the thread id; main() may loop forever.
 */
k_tid_t embedeval_start_app_main(int prio);

/*
 * Run the submission's main() to completion, for programs that do their job
 * and return. Returns 0 and stores main()'s return value in *ret when main()
 * returned within timeout; -EAGAIN when it was still running.
 */
int embedeval_run_app_main(k_timeout_t timeout, int *ret);

/*
 * For suites (needs <zephyr/ztest.h>): run main(); if it returns within
 * timeout it must return 0. A main() that stays in an idle loop is allowed;
 * the suite then judges the state it left.
 */
#define EMBEDEVAL_RUN_MAIN_EXPECT_OK(timeout) \\
	do { \\
		int embedeval_ret_ = -1; \\
		if (embedeval_run_app_main((timeout), &embedeval_ret_) == 0) { \\
			zassert_equal(embedeval_ret_, 0, "main() returned %d", embedeval_ret_); \\
		} \\
	} while (0)

#endif /* EMBEDEVAL_HARNESS_H */
"""

HARNESS_SOURCE = """\
/* embedeval hidden-test harness helpers (generated; not shown to the model). */
#include <errno.h>
#include "embedeval_harness.h"

K_THREAD_STACK_DEFINE(embedeval_app_main_stack, EMBEDEVAL_APP_MAIN_STACK);
static struct k_thread embedeval_app_main_thread;

static volatile int embedeval_app_main_ret;

static void embedeval_app_main_entry(void *a, void *b, void *c)
{
\tARG_UNUSED(a);
\tARG_UNUSED(b);
\tARG_UNUSED(c);
\tembedeval_app_main_ret = embedeval_app_main();
}

k_tid_t embedeval_start_app_main(int prio)
{
\treturn k_thread_create(&embedeval_app_main_thread, embedeval_app_main_stack,
\t\t\t       K_THREAD_STACK_SIZEOF(embedeval_app_main_stack),
\t\t\t       embedeval_app_main_entry, NULL, NULL, NULL, prio, 0,
\t\t\t       K_NO_WAIT);
}

int embedeval_run_app_main(k_timeout_t timeout, int *ret)
{
\tk_tid_t tid = embedeval_start_app_main(K_PRIO_PREEMPT(0));

\tif (k_thread_join(tid, timeout) != 0) {
\t\treturn -EAGAIN;
\t}
\t*ret = embedeval_app_main_ret;
\treturn 0;
}
"""

CMAKE_SNIPPET = f"""
# --- embedeval hidden test harness (not part of the case) ---
set_source_files_properties(${{CMAKE_CURRENT_SOURCE_DIR}}/src/main.c
  PROPERTIES COMPILE_DEFINITIONS "main={APP_MAIN}")
file(GLOB EMBEDEVAL_HIDDEN_SOURCES ${{CMAKE_CURRENT_SOURCE_DIR}}/{BUILD_SUBDIR}/*.c)
target_sources(app PRIVATE ${{EMBEDEVAL_HIDDEN_SOURCES}})
target_include_directories(app PRIVATE ${{CMAKE_CURRENT_SOURCE_DIR}}/{BUILD_SUBDIR})
"""


def hidden_test_sources(case_dir: Path) -> list[Path]:
    """The hidden suite's C files, sorted; empty when the case has none."""
    hidden = case_dir / HIDDEN_DIR
    if not hidden.is_dir():
        return []
    return sorted(p for p in hidden.glob("*.c") if p.is_file())


def has_hidden_tests(case_dir: Path) -> bool:
    return bool(hidden_test_sources(case_dir))


def install_harness(case_dir: Path, build_dir: Path) -> None:
    """Add the hidden suite to a prepared build tree.

    ``build_dir`` must already hold the case's ``CMakeLists.txt``, ``prj.conf``
    and ``src/main.c`` (see ``evaluator._prepare_build_dir``).
    """
    sources = hidden_test_sources(case_dir)
    if not sources:
        raise ValueError(f"{case_dir.name}: no hidden tests in {HIDDEN_DIR}")
    cmake = build_dir / "CMakeLists.txt"
    if not cmake.is_file():
        raise FileNotFoundError(f"{cmake} missing: prepare the build dir first")

    dest = build_dir / BUILD_SUBDIR
    dest.mkdir(exist_ok=True)
    for src in (case_dir / HIDDEN_DIR).iterdir():
        if src.is_file() and src.suffix in (".c", ".h"):
            shutil.copy2(src, dest / src.name)
    (dest / "embedeval_harness.h").write_text(HARNESS_HEADER, encoding="utf-8")
    (dest / "embedeval_harness.c").write_text(HARNESS_SOURCE, encoding="utf-8")

    with cmake.open("a", encoding="utf-8") as fh:
        fh.write(CMAKE_SNIPPET)

    conf_lines = ["", "# --- embedeval hidden test harness ---", "CONFIG_ZTEST=y"]
    extra = case_dir / HIDDEN_DIR / EXTRA_CONF
    if extra.is_file():
        conf_lines.append(extra.read_text(encoding="utf-8").strip())
    with (build_dir / "prj.conf").open("a", encoding="utf-8") as fh:
        fh.write("\n".join(conf_lines) + "\n")


@dataclass
class ZtestDiagnostics:
    """What one run of the hidden suite reported."""

    succeeded: bool = False  # SUCCESS_MARKER printed
    failed_marker: bool = False  # FAILURE_MARKER printed
    passed_suites: list[str] = field(default_factory=list)
    failed_suites: list[str] = field(default_factory=list)
    failed_tests: list[str] = field(default_factory=list)
    assertions: list[str] = field(default_factory=list)


def parse_ztest_log(log: str) -> ZtestDiagnostics:
    diag = ZtestDiagnostics(
        succeeded=SUCCESS_MARKER in log, failed_marker=FAILURE_MARKER in log
    )
    for verdict, suite in _SUITE_RE.findall(log):
        if verdict == "PASS":
            diag.passed_suites.append(suite)
        elif verdict == "FAIL":
            diag.failed_suites.append(suite)
    diag.failed_tests = _TEST_FAIL_RE.findall(log)
    for _line, test, message in _ASSERT_RE.findall(log):
        diag.assertions.append(f"{test}: {message.strip()}")
    return diag


def judge_ztest(diag: ZtestDiagnostics) -> list[str]:
    """One problem per defect; an empty list means every hidden suite passed."""
    if diag.failed_marker or diag.failed_suites or diag.failed_tests:
        problems = [f"failed: {t}" for t in diag.failed_tests] or [
            f"suite failed: {s}" for s in diag.failed_suites
        ]
        problems.extend(f"assertion: {a}" for a in diag.assertions)
        return problems or ["hidden tests reported failure"]
    if not diag.succeeded or not diag.passed_suites:
        return ["hidden tests did not finish (no Ztest summary before the timeout)"]
    return []
