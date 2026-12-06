"""Validate expected_output.txt keywords match reference printk calls."""

import re
from pathlib import Path

import pytest
import yaml

CASES_DIR = Path(__file__).parent.parent / "cases"

STRING_LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"')

PRINT_PATTERN = re.compile(
    r'(?:printk|printf|LOG_(?:INF|ERR|WRN|DBG))\s*\(\s*"([^"]*)"'
)


def _get_all_print_strings(code: str) -> str:
    """Extract all printk/LOG_* format strings concatenated."""
    return " ".join(PRINT_PATTERN.findall(code))


def _discover_cases_with_expected_output() -> list[tuple[str, Path]]:
    """Find all cases that have expected_output.txt."""
    # cases/ is two-level (cases/<sdk>/<case-id>/). A one-level glob here
    # matched nothing after the SDK-bucket migration, so every test in this
    # module silently ran zero cases (found 2026-12).
    items = []
    for eo in sorted(CASES_DIR.glob("*/*/checks/expected_output.txt")):
        case_id = eo.parent.parent.name
        items.append((case_id, eo))
    return items


CASES = _discover_cases_with_expected_output()


@pytest.mark.parametrize(
    "case_id,expected_file",
    CASES,
    ids=[c[0] for c in CASES],
)
def test_keywords_appear_in_reference(case_id: str, expected_file: Path) -> None:
    """Each keyword in expected_output.txt must trace to a printk in reference."""
    ref_file = expected_file.parent.parent / "reference" / "main.c"
    if not ref_file.exists():
        pytest.skip(f"No reference/main.c for {case_id}")

    code = ref_file.read_text(encoding="utf-8")
    all_prints = _get_all_print_strings(code)

    keywords = [
        kw.strip()
        for kw in expected_file.read_text(encoding="utf-8").splitlines()
        if kw.strip()
    ]
    assert keywords, f"{case_id}: expected_output.txt is empty"

    # Fallback for strings built outside the print call (a #define'd format,
    # a LOG_* module prefix): any string literal. Never the raw code — a
    # comment mentioning the keyword let threading-007 ship expecting
    # "singleton" while its reference only printed "Singleton demo started".
    all_literals = " ".join(STRING_LITERAL.findall(code))
    for kw in keywords:
        assert kw in all_prints or kw in all_literals, (
            f"{case_id}: keyword '{kw}' not found in any printk/LOG_* call"
        )


@pytest.mark.parametrize(
    "case_id,expected_file",
    CASES,
    ids=[c[0] for c in CASES],
)
def test_expected_output_not_empty(case_id: str, expected_file: Path) -> None:
    """Each expected_output.txt must have at least one non-empty line."""
    keywords = [
        kw.strip()
        for kw in expected_file.read_text(encoding="utf-8").splitlines()
        if kw.strip()
    ]
    assert len(keywords) >= 1, f"{case_id}: expected_output.txt has no keywords"


def _runtime_checked(case_dir: Path) -> bool:
    """True when L2 runs the firmware and validates its output."""
    meta = yaml.safe_load((case_dir / "metadata.yaml").read_text(encoding="utf-8"))
    return (
        (case_dir / "CMakeLists.txt").is_file()
        and not meta.get("l1_skip")
        and not meta.get("l2_skip")
        and not meta.get("build_board")
        and meta.get("platform") not in ("esp_idf", "stm32_hal")
    )


RUNTIME_CASES = [c for c in CASES if _runtime_checked(c[1].parent.parent)]


def test_case_discovery_finds_cases() -> None:
    """Guard against the glob silently matching nothing again."""
    assert len(CASES) >= 50
    assert len(RUNTIME_CASES) >= 30


@pytest.mark.parametrize(
    "case_id,expected_file",
    RUNTIME_CASES,
    ids=[c[0] for c in RUNTIME_CASES],
)
def test_runtime_keywords_stated_in_prompt(case_id: str, expected_file: Path) -> None:
    """A keyword L2 demands must be stated verbatim in the prompt.

    Unstated keywords made output validation a wording test: 17 of 19
    output_validation failures in the Opus 5 and Sonnet 5 runs were on
    cases whose prompt never named the required string (security-001
    wanted "AES-256-CBC encrypt/decrypt OK"; the prompt said "print
    success/failure").
    """
    prompt = (expected_file.parent.parent / "prompt.md").read_text(encoding="utf-8")
    keywords = [
        kw.strip()
        for kw in expected_file.read_text(encoding="utf-8").splitlines()
        if kw.strip()
    ]
    missing = [kw for kw in keywords if kw not in prompt]
    assert not missing, f"{case_id}: L2 keywords not stated in prompt: {missing}"
