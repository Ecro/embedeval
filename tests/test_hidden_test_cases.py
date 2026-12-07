"""Static guards for cases graded by hidden Ztest suites (checks/ztest/).

Docker proves a suite catches its seeded bugs (scripts/verify_hidden_tests.py);
these tests keep the parts that need no build honest: every symbol the suite
links against is named in the prompt (a hidden contract no model could meet is
a broken case), and every seeded bug really changes the reference.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest

from embedeval.runner import iter_case_dirs
from embedeval.ztest_harness import HIDDEN_DIR, has_hidden_tests

ROOTS = [Path("cases"), Path("../embedeval-private/cases")]
CASES = sorted(
    (d for root in ROOTS if root.is_dir() for d in iter_case_dirs(root)),
    key=lambda d: d.name,
)
HIDDEN_CASES = [d for d in CASES if has_hidden_tests(d)]
MIN_NEGATIVES = 3

# Top-level declarations of the submission's symbols in a suite:
#   int nvs_store_init(void);            extern volatile int counter;
_PROTOTYPE = re.compile(
    r"^(?!static\b)[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{}]*\)\s*;", re.M
)
_EXTERN_VAR = re.compile(r"^extern\s+[\w \t\*]*?\b(\w+)\s*(?:\[[^\]]*\])?\s*;", re.M)
# Non-static functions the suite *defines* are hooks the submission must call
# (e.g. void consume_value(uint32_t value) { ... }).
_HOOK = re.compile(r"^(?!static\b)[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{}]*\)\s*\{", re.M)
# Harness and SDK functions a suite may declare without the prompt naming them.
_PROVIDED = {"embedeval_app_main", "embedeval_start_app_main"}


def _interface(case_dir: Path) -> set[str]:
    names: set[str] = set()
    for src in (case_dir / HIDDEN_DIR).glob("*.c"):
        text = src.read_text(encoding="utf-8")
        names.update(_PROTOTYPE.findall(text))
        names.update(_EXTERN_VAR.findall(text))
        names.update(_HOOK.findall(text))
    return names - _PROVIDED


def _negatives(case_dir: Path) -> list[dict[str, Any]]:
    path = case_dir / "checks" / "ztest_negatives.py"
    spec = importlib.util.spec_from_file_location(f"ztneg_{case_dir.name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return list(module.NEGATIVES)


def test_hidden_cases_are_discovered() -> None:
    # A glob that silently matches nothing would pass every test below.
    assert len(HIDDEN_CASES) >= 5


def _runs_main(case_dir: Path) -> bool:
    """The suite drives the submission through main() alone."""
    return any(
        re.search(
            r"\b(?:embedeval_(?:run|start)_app_main|EMBEDEVAL_RUN_MAIN_EXPECT_OK)\s*\(",
            src.read_text("utf-8"),
        )
        for src in (case_dir / HIDDEN_DIR).glob("*.c")
    )


@pytest.mark.parametrize("case_dir", HIDDEN_CASES, ids=lambda d: d.name)
def test_interface_is_named_in_prompt(case_dir: Path) -> None:
    prompt = (case_dir / "prompt.md").read_text(encoding="utf-8")
    names = _interface(case_dir)
    # A suite with no submission symbols must at least run main(); otherwise
    # it tests nothing the model wrote.
    assert names or _runs_main(case_dir), "suite declares no submission symbols"
    missing = sorted(n for n in names if not re.search(rf"\b{n}\b", prompt))
    assert not missing, f"suite links against symbols the prompt never names: {missing}"


@pytest.mark.parametrize("case_dir", HIDDEN_CASES, ids=lambda d: d.name)
def test_seeded_bugs_change_the_reference(case_dir: Path) -> None:
    assert (case_dir / "checks" / "ztest_negatives.py").is_file()
    negatives = _negatives(case_dir)
    assert len(negatives) >= MIN_NEGATIVES
    ref = (case_dir / "reference" / "main.c").read_text(encoding="utf-8")
    names = [n["name"] for n in negatives]
    assert len(names) == len(set(names)), "duplicate negative names"
    for neg in negatives:
        assert neg["mutation"](ref) != ref, f"{neg['name']} changes nothing"


@pytest.mark.parametrize("case_dir", HIDDEN_CASES, ids=lambda d: d.name)
def test_no_stdout_keywords_alongside(case_dir: Path) -> None:
    # Level F replaces wording checks; keeping both re-introduces them.
    assert not (case_dir / "checks" / "expected_output.txt").exists()


class TestInterfaceParser:
    def test_prototypes_and_externs(self, tmp_path: Path) -> None:
        case = tmp_path / "c"
        (case / HIDDEN_DIR).mkdir(parents=True)
        (case / HIDDEN_DIR / "t.c").write_text(
            "#include <zephyr/ztest.h>\n"
            "int nvs_store_init(void);\n"
            "int rb_get(uint8_t *byte);\n"
            "extern volatile int counter;\n"
            "static void helper(void);\n"
            "int embedeval_app_main(void);\n"
            "ZTEST(s, t) { zassert_equal(rb_get(NULL), 0); }\n"
        )
        assert _interface(case) == {"nvs_store_init", "rb_get", "counter"}

    def test_hooks_the_suite_defines_are_interface(self, tmp_path: Path) -> None:
        case = tmp_path / "c"
        (case / HIDDEN_DIR).mkdir(parents=True)
        (case / HIDDEN_DIR / "t.c").write_text(
            "void consume_value(uint32_t value)\n{\n}\n"
            "static void *setup(void)\n{\n\treturn NULL;\n}\n"
            "ZTEST(suite, test_x)\n{\n}\n"
            "ZTEST_SUITE(suite, NULL, setup, NULL, NULL, NULL);\n"
        )
        assert _interface(case) == {"consume_value"}

    def test_main_only_suite(self, tmp_path: Path) -> None:
        case = tmp_path / "c"
        (case / HIDDEN_DIR).mkdir(parents=True)
        (case / HIDDEN_DIR / "t.c").write_text(
            '#include "embedeval_harness.h"\n'
            "ZTEST(s, t)\n{\n\tint ret;\n"
            "\tzassert_ok(embedeval_run_app_main(K_SECONDS(5), &ret));\n}\n"
        )
        assert _interface(case) == set()
        assert _runs_main(case)

    def test_suite_without_main_or_symbols(self, tmp_path: Path) -> None:
        case = tmp_path / "c"
        (case / HIDDEN_DIR).mkdir(parents=True)
        (case / HIDDEN_DIR / "t.c").write_text("ZTEST(s, t)\n{\n}\n")
        assert not _runs_main(case)

    def test_main_only_suite_via_macro(self, tmp_path: Path) -> None:
        case = tmp_path / "c"
        (case / HIDDEN_DIR).mkdir(parents=True)
        (case / HIDDEN_DIR / "t.c").write_text(
            "ZTEST(s, t)\n{\n\tEMBEDEVAL_RUN_MAIN_EXPECT_OK(K_SECONDS(5));\n}\n"
        )
        assert _runs_main(case)
