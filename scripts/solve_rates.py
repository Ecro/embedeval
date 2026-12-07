"""Per-case solve rates from archived runs, beside the authored labels.

Difficulty labels in ``metadata.yaml`` are authored and stay that way: once
grader defects were fixed, Sonnet 5.5 passed 251 of 267 cases in all three
samples, so labels derived from one model's pass rate would call almost
everything "easy". This reports the empirical solve rate next to each label
instead, and lists the cases that still discriminate.

Usage:
    uv run python scripts/solve_rates.py \\
        --runs results/runs/<date>_<model>_n1 results/runs/<date>_<model>_n2 ... \\
        --private-cases ../embedeval-private/cases \\
        --output docs/SOLVE-RATES.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from embedeval.difficulty import calibrate_difficulty, solve_rate_markdown
from embedeval.models import DifficultyTier, EvalResult
from embedeval.runner import iter_case_dirs, load_case_metadata
from embedeval.verification import classify_case


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", nargs="+", type=Path, required=True)
    parser.add_argument("--cases", type=Path, default=Path("cases"))
    parser.add_argument("--private-cases", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    results: list[EvalResult] = []
    for run in args.runs:
        details = sorted((run / "details").glob("*.json"))
        if not details:
            print(f"error: no details/*.json in {run}", file=sys.stderr)
            return 1
        for f in details:
            results.append(EvalResult.model_validate(json.loads(f.read_text())))

    roots = [args.cases] + ([args.private_cases] if args.private_cases else [])
    labels: dict[str, DifficultyTier] = {}
    info: dict[str, dict[str, str]] = {}
    for root in roots:
        for case_dir in iter_case_dirs(root):
            meta = load_case_metadata(case_dir)
            if meta is None:
                print(f"error: unreadable metadata in {case_dir}", file=sys.stderr)
                return 1
            labels[meta.id] = meta.difficulty
            info[meta.id] = {
                "category": meta.category.value,
                "level": classify_case(case_dir).value,
            }
    missing = sorted({r.case_id for r in results} - labels.keys())
    if missing:
        print(
            f"error: no metadata for {len(missing)} cases, e.g. {missing[:3]}",
            file=sys.stderr,
        )
        return 1

    report = calibrate_difficulty(results, labels)
    md = solve_rate_markdown(report, info)
    if args.output:
        args.output.write_text(md)
        print(f"wrote {args.output}")
    else:
        print(md, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
