"""Prove each hidden Ztest suite (checks/ztest/) grades what it claims.

For every case with a hidden suite:
  1. the reference must pass L1 (build with the suite linked in) and L2
     (every hidden test passes);
  2. every seeded bug in checks/ztest_negatives.py must build (L1) and then
     fail the hidden tests (L2): a mutation that does not compile proves
     nothing about the suite.

Only L1/L2 run, so a mutation is judged by the hidden tests alone, not by an
L0/L3 regex that happens to reject it first.

Needs the benchmark image:
    EMBEDEVAL_ENABLE_BUILD=docker sg docker -c \
        "uv run python scripts/verify_hidden_tests.py [--private-cases DIR] [case ...]"
Exit code 1 if any reference fails or any mutation survives.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from typing import Any

from embedeval.evaluator import (
    DEFAULT_TIMEOUT,
    _prepare_build_dir,
    _remove_build_dir,
    _run_compile_gate,
    _run_runtime,
)
from embedeval.runner import iter_case_dirs
from embedeval.ztest_harness import has_hidden_tests

NEGATIVES_FILE = Path("checks") / "ztest_negatives.py"


def _l1_l2(case_dir: Path, code: str) -> tuple[bool, str]:
    """(passed, short reason) for L1 then L2 on ``code``."""
    build_dir = _prepare_build_dir(case_dir, code)
    try:
        l1 = _run_compile_gate(case_dir, code, DEFAULT_TIMEOUT, build_dir)
        if not l1.passed:
            return False, "L1: " + (l1.error or "build failed").splitlines()[0][:160]
        l2 = _run_runtime(case_dir, code, DEFAULT_TIMEOUT, build_dir)
        if not l2.passed:
            failed = [d for d in l2.details if not d.passed]
            why = failed[0].actual if failed else (l2.error or "")
            return False, "L2: " + why[:300]
        ran = [d for d in l2.details if d.check_name == "hidden_tests"]
        if not ran:
            return False, "L2 passed without running the hidden tests"
        return True, "pass"
    finally:
        _remove_build_dir(build_dir)


def _load_negatives(case_dir: Path) -> list[dict[str, Any]]:
    path = case_dir / NEGATIVES_FILE
    if not path.is_file():
        return []
    spec = importlib.util.spec_from_file_location(f"ztneg_{case_dir.name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return list(getattr(module, "NEGATIVES", []))


def verify_case(case_dir: Path) -> list[str]:
    """Return problems; empty when the suite is proven."""
    problems: list[str] = []
    ref = (case_dir / "reference" / "main.c").read_text(encoding="utf-8")
    ok, why = _l1_l2(case_dir, ref)
    print(f"  reference: {why}")
    if not ok:
        return [f"{case_dir.name}: reference fails ({why})"]

    negatives = _load_negatives(case_dir)
    if not negatives:
        problems.append(f"{case_dir.name}: no {NEGATIVES_FILE}")
    for neg in negatives:
        mutated = neg["mutation"](ref)
        if mutated == ref:
            problems.append(f"{case_dir.name}/{neg['name']}: mutation changed nothing")
            print(f"  {neg['name']}: NO-OP")
            continue
        ok, why = _l1_l2(case_dir, mutated)
        if ok:
            verdict = "SURVIVED"
            problems.append(f"{case_dir.name}/{neg['name']}: survived the hidden tests")
        elif why.startswith("L1"):
            # A seeded bug that does not build proves nothing about the suite.
            verdict = "DOES NOT BUILD"
            problems.append(f"{case_dir.name}/{neg['name']}: mutation does not build")
        else:
            verdict = "caught"
        print(f"  {neg['name']}: {verdict} ({why[:120]})")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", nargs="*", help="case ids (default: all)")
    parser.add_argument("--cases-dir", type=Path, default=Path("cases"))
    parser.add_argument("--private-cases", type=Path, default=None)
    args = parser.parse_args()

    roots = [args.cases_dir] + ([args.private_cases] if args.private_cases else [])
    dirs = [
        d
        for root in roots
        for d in iter_case_dirs(root)
        if has_hidden_tests(d) and (not args.cases or d.name in args.cases)
    ]
    if not dirs:
        print("no cases with hidden tests matched")
        return 1

    problems: list[str] = []
    for case_dir in sorted(dirs, key=lambda d: d.name):
        print(case_dir.name)
        problems.extend(verify_case(case_dir))

    print()
    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"all {len(dirs)} hidden suites proven")
    return 0


if __name__ == "__main__":
    sys.exit(main())
