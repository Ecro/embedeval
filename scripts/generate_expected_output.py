"""Generate expected_output.txt (L2 output keywords) from what the PROMPT mandates.

L2 output validation is a case-sensitive substring match on the firmware's
stdout. A keyword is therefore only fair if the prompt told the model to print
exactly that text. This script keeps a keyword only when it is:

1. quoted in prompt.md ("..." or `...`) — the spec names the literal output, and
2. printed by reference/main.c (printk/printf/LOG_* literal) — the reference
   honours that spec, so the reference still passes L2, and
3. not an error-path message ("... FAILED", "error ...") — those must not
   appear on a successful run.

Cases whose prompt mandates no literal output get no expected_output.txt:
L2 then checks that the firmware runs without crashing, nothing more.

A prompt may quote mutually exclusive outputs ("KEY SECURE" or "KEY EXPOSED");
the reference contains both literals but prints one. --verify-runtime runs the
reference through the evaluator (Docker build + native_sim) and drops every
keyword its stdout does not contain, so the reference is proven to pass L2.
Cases whose L2 does not run (l1_skip, l2_skip, hardware board) keep the static
selection — the file is inert there.

Prior incident (2026-12-06): the first version of this script copied 1-3
printk prefixes from the *reference* regardless of the prompt. 139 of 230
keywords (60%) were never mentioned in any prompt, so L2 scored wording rather
than behaviour: security-008's prompt says print "HMAC OK" followed by the MAC
bytes, the check demanded "HMAC OK:", and a model that printed exactly what the
prompt asked failed. 14 of 16 Sonnet 5.5 L2 failures in one run were correct
programs worded differently.

Usage:
    uv run python scripts/generate_expected_output.py --dry-run
    uv run python scripts/generate_expected_output.py --overwrite
    uv run python scripts/generate_expected_output.py --overwrite \\
        --cases ../embedeval-private/cases
    EMBEDEVAL_ENABLE_BUILD=docker uv run python \\
        scripts/generate_expected_output.py --overwrite --verify-runtime

--overwrite rewrites existing files and deletes those whose prompt mandates
no output. Without it, existing files are left alone. A case that has no
expected_output.txt only gets one with --create: adding an output check to a
case is a scoring change, not a fix, and must be chosen deliberately.
"""

from __future__ import annotations

import argparse
import ast
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = REPO_ROOT / "cases"

# Patterns that match printk/printf/LOG_* calls
PRINT_PATTERNS = [
    r'printk\s*\(\s*"([^"]*)"',
    r'printf\s*\(\s*"([^"]*)"',
    r'LOG_(?:INF|ERR|WRN|DBG)\s*\(\s*"([^"]*)"',
]

# Quoted spans in a prompt: "..." or `...`, single line.
PROMPT_QUOTE = re.compile(r'"([^"\n]+)"|`([^`\n]+)`')

# A printf conversion specifier, including flags/width/precision/length.
FORMAT_SPEC = re.compile(r"%[-+0 #]*\d*(?:\.\d+)?(?:hh|h|ll|l|z|j|t)?[diouxXcspfeEgG%]")

# Words that mark an error/failure message — never expected on a good run.
ERROR_INDICATORS = [
    "failed",
    "fail:",
    "fail ",
    "error",
    "err:",
    "fault",
    "invalid",
    "could not",
    "unable to",
    "cannot",
    "not found",
    "not ready",
    "not supported",
    "rejected",
    "timed out",
    "timeout",
    "critical",
    "warn:",
    "warning",
    "mismatch",
]

MIN_KEYWORD_LEN = 2


def is_kconfig_only(code: str) -> bool:
    """Check if the file is a Kconfig fragment, not C code."""
    lines = [ln.strip() for ln in code.splitlines() if ln.strip()]
    if not lines:
        return True
    config_lines = sum(1 for ln in lines if ln.startswith("CONFIG_"))
    has_include = any("#include" in ln for ln in lines)
    has_main = any("main" in ln for ln in lines)
    return config_lines > 0 and not has_include and not has_main


def reference_print_strings(code: str) -> list[str]:
    """All printk/printf/LOG_* format-string literals in the reference."""
    strings: list[str] = []
    for pattern in PRINT_PATTERNS:
        strings.extend(re.findall(pattern, code))
    return strings


def literal_prefix(text: str) -> str:
    """The literal text before the first format specifier, cleaned of escapes."""
    prefix = FORMAT_SPEC.split(text, maxsplit=1)[0]
    prefix = prefix.replace("\\n", "").replace("\\t", "").replace('\\"', "")
    return prefix.strip()


def is_error_message(keyword: str) -> bool:
    """Check if a keyword looks like an error/failure message."""
    lower = keyword.lower()
    return any(ind in lower for ind in ERROR_INDICATORS)


def prompt_quoted_strings(prompt: str) -> list[str]:
    """Every quoted span in the prompt, in order of appearance."""
    return [a or b for a, b in PROMPT_QUOTE.findall(prompt)]


def extract_keywords(prompt: str, code: str) -> list[str]:
    """Keywords the prompt mandates verbatim and the reference actually prints.

    Returns an empty list when the prompt names no literal output, or when the
    reference never prints what the prompt quotes.
    """
    printed = [literal_prefix(s) for s in reference_print_strings(code)]
    keywords: list[str] = []
    for quoted in prompt_quoted_strings(prompt):
        keyword = literal_prefix(quoted)
        if len(keyword) < MIN_KEYWORD_LEN or is_error_message(keyword):
            continue
        if not any(keyword in p for p in printed):
            continue
        if keyword not in keywords:
            keywords.append(keyword)
    # Drop keywords that are substrings of another selected keyword: the
    # longer one already implies the shorter.
    return [k for k in keywords if not any(k != o and k in o for o in keywords)]


def parse_missing(actual: str) -> list[str]:
    """Parse the evaluator's output_validation detail ("Missing: [...]")."""
    if not actual.startswith("Missing: "):
        return []
    parsed = ast.literal_eval(actual[len("Missing: ") :])
    return [str(k) for k in parsed]


def keywords_missing_at_runtime(
    case_dir: Path, code: str, keywords: list[str]
) -> list[str] | None:
    """Run the reference with `keywords` as L2 expectations; return the absent ones.

    Returns None when L2 does not execute for this case (skip markers, no
    build environment, hardware board) — nothing can be verified then.
    Raises RuntimeError when the reference fails before or at runtime start,
    which is a broken case, not a keyword problem.
    """
    from embedeval.evaluator import evaluate

    with tempfile.TemporaryDirectory(prefix="expected_output_") as tmp:
        work = Path(tmp) / case_dir.name
        shutil.copytree(case_dir, work)
        (work / "checks" / "expected_output.txt").write_text(
            "\n".join(keywords) + "\n", encoding="utf-8"
        )
        result = evaluate(work, code, model="reference")

    layer2 = next((lay for lay in result.layers if lay.layer == 2), None)
    if layer2 is None:
        raise RuntimeError(
            f"{case_dir.name}: reference failed at L{result.failed_at_layer} "
            "before runtime"
        )
    details = {d.check_name: d for d in layer2.details}
    if "output_validation" not in details:
        if "runtime_started" in details and not details["runtime_started"].passed:
            raise RuntimeError(f"{case_dir.name}: reference crashed at runtime")
        return None
    return parse_missing(details["output_validation"].actual)


def get_platform(case_dir: Path) -> str:
    """Read platform from metadata.yaml."""
    meta = case_dir / "metadata.yaml"
    if not meta.exists():
        return "unknown"
    for line in meta.read_text(encoding="utf-8").splitlines():
        if line.startswith("platform:"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=CASES_DIR)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument(
        "--create",
        action="store_true",
        help="Also create expected_output.txt for cases that have none",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--verify-runtime",
        action="store_true",
        help="Run each reference (needs EMBEDEVAL_ENABLE_BUILD=docker) and "
        "drop keywords its stdout does not contain",
    )
    args = parser.parse_args(argv)
    if (args.overwrite or args.create) and not (args.verify_runtime or args.dry_run):
        # Without the runtime pass, mutually exclusive outputs the prompt
        # quotes ("KEY SECURE" / "KEY EXPOSED") would both become required and
        # the reference itself would fail L2.
        parser.error("--overwrite/--create write files: add --verify-runtime")

    sys.path.insert(0, str(REPO_ROOT / "src"))
    from embedeval.runner import iter_case_dirs  # noqa: E402

    written = removed = unchanged = skipped = 0
    broken: list[str] = []
    for case_dir in iter_case_dirs(args.cases):
        ref_file = case_dir / "reference" / "main.c"
        prompt_file = case_dir / "prompt.md"
        if get_platform(case_dir) != "native_sim" or not ref_file.exists():
            skipped += 1
            continue
        code = ref_file.read_text(encoding="utf-8")
        if is_kconfig_only(code) or not prompt_file.exists():
            skipped += 1
            continue

        keywords = extract_keywords(prompt_file.read_text(encoding="utf-8"), code)
        output_file = case_dir / "checks" / "expected_output.txt"
        exists = output_file.exists()
        if exists and not args.overwrite:
            unchanged += 1
            continue
        if not exists and not args.create:
            skipped += 1
            continue

        if keywords and args.verify_runtime:
            try:
                missing = keywords_missing_at_runtime(case_dir, code, keywords)
            except RuntimeError as exc:
                broken.append(str(exc))
                print(f"  BROKEN {exc} — left untouched")
                continue
            if missing:
                print(f"  drop   {case_dir.name}: not printed at runtime {missing}")
                keywords = [k for k in keywords if k not in missing]

        if keywords:
            content = "\n".join(keywords) + "\n"
            if exists and output_file.read_text(encoding="utf-8") == content:
                unchanged += 1
                continue
            print(f"  write  {case_dir.name}: {keywords}")
            if not args.dry_run:
                output_file.parent.mkdir(parents=True, exist_ok=True)
                output_file.write_text(content, encoding="utf-8")
            written += 1
        elif exists:
            print(f"  remove {case_dir.name}: prompt mandates no literal output")
            if not args.dry_run:
                output_file.unlink()
            removed += 1

    print(f"\n{'DRY RUN — ' if args.dry_run else ''}Summary:")
    print(f"  Written:   {written}")
    print(f"  Removed:   {removed}")
    print(f"  Unchanged: {unchanged}")
    print(f"  Skipped (not native_sim / no C ref / no file, no --create): {skipped}")
    if broken:
        print(f"  BROKEN references (fix the case first): {len(broken)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
