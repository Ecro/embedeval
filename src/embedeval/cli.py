"""EmbedEval CLI."""

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Optional

import typer

from embedeval import __version__
from embedeval.context_diagnose import DEFAULT_GAP_THRESHOLD_PP
from embedeval.models import CaseCategory, DifficultyTier, EvalResult, Sdk, Visibility


def _parse_sdk_filter(raw: str | None) -> list[Sdk]:
    """Parse a comma-separated --sdk string into a list of Sdk enum values.

    Empty/None returns an empty list (no filter). Unknown values raise a
    typer.Exit with a readable error listing the valid buckets.
    """
    if not raw:
        return []
    result: list[Sdk] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            result.append(Sdk(token))
        except ValueError as exc:
            valid = ", ".join(s.value for s in Sdk)
            typer.echo(
                f"Error: unknown --sdk value '{token}'. Valid: {valid}", err=True
            )
            raise typer.Exit(code=1) from exc
    return result


if TYPE_CHECKING:
    from embedeval.models import (
        BenchmarkReport,
        CaseMetadata,
        EvalResult,
        VerificationLevel,
    )
    from embedeval.test_tracker import TrackerData

app = typer.Typer(help="EmbedEval: Embedded firmware LLM benchmark")

logger = logging.getLogger(__name__)

# Matches LAYER_ORDER in reporter.py — kept here to synthesize per-layer
# result fields when rebuilding EvalResults from tracker entries.
_LAYER_NAMES: list[str] = [
    "static_analysis",
    "compile_gate",
    "runtime_execution",
    "static_heuristic",
    "test_quality_proof",
]


def _build_comprehensive_results(
    new_results: list["EvalResult"],
    tracker: "TrackerData",
    model: str,
    all_cases_meta: dict[str, "CaseMetadata"],
    case_levels: dict[str, "VerificationLevel"] | None = None,
) -> list["EvalResult"]:
    """Merge the current run's EvalResults with prior tracker state.

    Leaderboard/run-archive consumers expect a *comprehensive* per-model
    snapshot, not just the cases that happened to be retested this run.
    For every case in the tracker that isn't in `new_results`, this
    synthesizes a minimal EvalResult from the stored pass/failed_layer
    plus CaseMetadata (category/tier/reasoning types). New results take
    priority when a case_id overlaps.

    Cases with orphaned tracker entries (no matching CaseMetadata,
    e.g. deleted TCs) are skipped to avoid polluting aggregates.

    ``case_levels`` supplies each case's *current* verification level: the
    tracker does not store one, so a synthesized result is classified by the
    case as it is now, which may be deeper or shallower than when it ran.
    """
    from embedeval.models import EvalResult, LayerResult, TokenUsage

    new_ids = {r.case_id for r in new_results}
    merged: list[EvalResult] = list(new_results)

    prior = tracker.results.get(model, {})
    for case_id, cr in prior.items():
        if case_id in new_ids:
            continue
        meta = all_cases_meta.get(case_id)
        if meta is None:
            continue

        failed_layer = cr.failed_at_layer
        layers: list[LayerResult] = []
        for idx, name in enumerate(_LAYER_NAMES):
            if cr.passed:
                layer_passed = True
                layer_error: str | None = None
            elif failed_layer is None:
                layer_passed = False
                layer_error = None
            elif idx < failed_layer:
                layer_passed = True
                layer_error = None
            elif idx == failed_layer:
                layer_passed = False
                layer_error = None
            else:
                # Layers after the failing one get the same "skipped
                # due to earlier failure" marker that the real evaluator
                # emits — scorer._count_quality_passes keys off this
                # marker to avoid penalising L3 when L1/L2 broke.
                layer_passed = False
                layer_error = f"Skipped: layer {failed_layer} failed"
            layers.append(
                LayerResult(
                    layer=idx,
                    name=name,
                    passed=layer_passed,
                    details=[],
                    duration_seconds=0.0,
                    error=layer_error,
                )
            )

        merged.append(
            EvalResult(
                case_id=case_id,
                category=meta.category,
                sdk=meta.sdk,
                model=model,
                attempt=1,
                generated_code="",
                layers=layers,
                failed_at_layer=failed_layer,
                passed=cr.passed,
                total_score=1.0 if cr.passed else 0.0,
                duration_seconds=0.0,
                token_usage=TokenUsage(
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                ),
                cost_usd=0.0,
                tier=meta.tier,
                reasoning_types=meta.reasoning_types,
                verification_level=(case_levels or {}).get(case_id),
                task_format=meta.task_format,
            )
        )

    return merged


def _tracker_model_reports(
    tracker: "TrackerData",
    all_cases_meta: dict[str, "CaseMetadata"],
    case_levels: dict[str, "VerificationLevel"],
    scenario: str,
    skip_model: str | None = None,
) -> list[tuple[str, list["EvalResult"], "BenchmarkReport"]]:
    """Score every tracked model from tracker verdicts alone (no re-run).

    Skips ``mock``, ``skip_model`` and models with no surviving cases.
    """
    from embedeval.scorer import score as score_results
    from embedeval.test_tracker import contamination_note

    reports = []
    for name in sorted(tracker.results.keys()):
        if name in ("mock", skip_model):
            continue
        merged = _build_comprehensive_results(
            [], tracker, name, all_cases_meta, case_levels
        )
        if not merged:
            continue
        report = score_results(merged)
        report.scenario = scenario
        report.not_comparable = contamination_note(tracker, name)
        reports.append((name, merged, report))
    return reports


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """EmbedEval benchmark tool."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    if ctx.invoked_subcommand is None:
        typer.echo(f"EmbedEval v{__version__} — use --help for commands")


@app.command()
def run(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    model: Annotated[
        str,
        typer.Option("--model", "-m", help="LLM model to evaluate"),
    ] = "mock",
    category: Annotated[
        Optional[str],
        typer.Option("--category", "-c", help="Filter by category"),
    ] = None,
    difficulty: Annotated[
        Optional[str],
        typer.Option("--difficulty", "-d", help="Filter by difficulty"),
    ] = None,
    output_dir: Annotated[
        Path,
        typer.Option("--output-dir", "-o", help="Output directory for results"),
    ] = Path("results"),
    attempts: Annotated[
        int,
        typer.Option("--attempts", "-a", help="Number of attempts per case"),
    ] = 1,
    tier: Annotated[
        Optional[str],
        typer.Option(
            "--tier",
            help="Filter by tier: sanity, core, challenge (comma-separated)",
        ),
    ] = None,
    sdk: Annotated[
        Optional[str],
        typer.Option(
            "--sdk",
            help=(
                "Filter by SDK bucket (comma-separated): zephyr, "
                "embedded-linux, freertos, esp-idf, stm32-hal"
            ),
        ),
    ] = None,
    visibility: Annotated[
        str | None,
        typer.Option("--visibility", help="Filter by visibility (public/private)"),
    ] = None,
    after_date: Annotated[
        str | None,
        typer.Option(
            "--after-date",
            help="Only include cases created after this date (YYYY-MM-DD)",
        ),
    ] = None,
    feedback_rounds: Annotated[
        int,
        typer.Option(
            "--feedback-rounds", "-f", help="Compiler feedback rounds (0=disabled)"
        ),
    ] = 0,
    temperature: Annotated[
        Optional[float],
        typer.Option(
            "--temperature",
            "-t",
            help="Not supported: models run at their provider's default",
        ),
    ] = None,
    scenario: Annotated[
        str,
        typer.Option(
            "--scenario",
            "-s",
            help="Evaluation scenario: generation or bugfix",
        ),
    ] = "generation",
    include_private: Annotated[
        bool,
        typer.Option(
            "--include-private",
            help="Include private held-out cases (default: public only)",
        ),
    ] = False,
    private_cases: Annotated[
        Optional[Path],
        typer.Option(
            "--private-cases",
            help="Path to private cases directory (separate repo)",
        ),
    ] = None,
    retest_only: Annotated[
        bool,
        typer.Option(
            "--retest-only",
            help="Only run cases that changed since last test or were never tested",
        ),
    ] = False,
    run_id: Annotated[
        Optional[str],
        typer.Option(
            "--run-id",
            help=(
                "Distinct tag appended to the run archive directory "
                "(e.g. 'n1', 'n2') so multiple runs of the same model on "
                "the same day don't overwrite each other — required when "
                "collecting n>=2 samples for CI analysis"
            ),
        ),
    ] = None,
    context_pack: Annotated[
        Optional[str],
        typer.Option(
            "--context-pack",
            help=(
                "Path to a global context file prepended to every prompt "
                "(e.g. team's CLAUDE.md). Special value 'expert' uses the "
                "bundled expert pack at "
                "src/embedeval/context_packs/expert.md. See "
                "docs/CONTEXT-QUALITY-MODE.md."
            ),
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Run benchmark evaluation on cases."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    # The value was only ever written into the report, never sent; current
    # Claude models reject the parameter.
    if temperature is not None:
        typer.echo(
            "Error: --temperature is not supported. Models run at their "
            "provider's default; pin effort in the model name instead, e.g. "
            "claude-code://claude-opus-5-6@high.",
            err=True,
        )
        raise typer.Exit(code=1)

    if scenario not in ("generation", "bugfix"):
        typer.echo(f"Unknown scenario: {scenario}. Use 'generation' or 'bugfix'.")
        raise typer.Exit(code=1)

    # Context Quality Mode is wired through the generation path only.
    # bugfix.run_bugfix_benchmark calls call_model() without forwarding
    # context_pack, so allowing the flag here would silently strip the pack
    # while still recording its hash in the tracker — a data-integrity trap.
    if scenario == "bugfix" and context_pack is not None:
        typer.echo(
            "Error: --context-pack is not supported for --scenario bugfix. "
            "Use --scenario generation, or run bugfix without --context-pack.",
            err=True,
        )
        raise typer.Exit(code=1)

    from embedeval.models import CaseTier
    from embedeval.runner import BenchmarkAbortedError, Filters, run_benchmark

    filters = Filters()
    if category:
        filters.categories = [CaseCategory(category)]
    if difficulty:
        filters.difficulties = [DifficultyTier(difficulty)]
    if tier:
        filters.tiers = [CaseTier(t.strip()) for t in tier.split(",")]
    if sdk:
        filters.sdks = _parse_sdk_filter(sdk)
    if visibility:
        filters.visibility = Visibility(visibility)
    if after_date:
        filters.after_date = after_date

    # Build case_dir_map covering all discoverable cases (public + private).
    # Needed so update_tracker and generate_results_doc can hash private
    # cases correctly — without it they'd resolve to non-existent paths
    # under cases_dir and record the empty-content hash.
    from embedeval.runner import discover_cases as _discover

    case_dir_map: dict[str, Path] = {meta.id: cd for cd, meta in _discover(cases_dir)}
    if private_cases:
        for cd, meta in _discover(private_cases):
            case_dir_map[meta.id] = cd

    # Retest-only filtering
    if retest_only:
        from embedeval.runner import filter_cases as _filter
        from embedeval.test_tracker import (
            find_cases_needing_retest,
            load_tracker,
        )

        tracker = load_tracker(output_dir)
        all_cases = _discover(cases_dir)
        if private_cases:
            all_cases.extend(_discover(private_cases))
        # Apply same visibility filter that run_benchmark will use,
        # so we don't count private cases that will be excluded later
        retest_filters = Filters(
            categories=filters.categories,
            difficulties=filters.difficulties,
            tiers=filters.tiers,
            sdks=filters.sdks,
            tags=filters.tags,
            visibility=filters.visibility
            if filters.visibility is not None
            else (None if include_private else Visibility.PUBLIC),
            after_date=filters.after_date,
        )
        selected = _filter(all_cases, retest_filters)
        all_case_ids = [meta.id for _, meta in selected]
        needs_retest = find_cases_needing_retest(
            tracker,
            model,
            cases_dir,
            all_case_ids,
            case_dir_map=case_dir_map,
        )
        if not needs_retest:
            typer.echo("All cases up to date — nothing to retest.")
            raise typer.Exit(code=0)
        typer.echo(
            f"Retest: {len(needs_retest)}/{len(all_case_ids)} cases need retesting"
        )
        # Override filters to only include cases needing retest
        filters.case_ids = needs_retest

    # Resolve and load context pack (D1: prepend to every prompt; D3: hash content)
    context_pack_text: str | None = None
    context_pack_hash: str | None = None
    if context_pack is not None:
        from embedeval.context_pack import (
            ContextPackTooLargeError,
            hash_context_pack,
            resolve_context_pack,
        )

        try:
            pack_path = resolve_context_pack(context_pack)
            context_pack_text = pack_path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        # Empty pack would hash to a stable non-null value but produce no
        # prompt change (_build_full_prompt strips whitespace-only packs).
        # That mismatch silently poisons the tracker for future bare runs
        # in the same output_dir.
        if not context_pack_text.strip():
            typer.echo(
                f"Error: context pack file is empty or whitespace-only: {pack_path}",
                err=True,
            )
            raise typer.Exit(code=1)
        try:
            context_pack_hash = hash_context_pack(context_pack_text)
        except ContextPackTooLargeError as exc:
            typer.echo(
                f"Warning: {exc}. Continuing — long packs may dilute LLM "
                f"attention or be ignored.",
                err=True,
            )
            # Bypass the size guard but reuse the canonical hash impl
            # so cli.py and context_pack.py can't drift apart.
            from embedeval.context_pack import _hash_raw

            context_pack_hash = _hash_raw(context_pack_text)
        typer.echo(
            f"Context pack: {pack_path.name} "
            f"(hash={context_pack_hash}, {len(context_pack_text)} chars)"
        )

    typer.echo(
        f"Running benchmark: model={model}, cases={cases_dir}, scenario={scenario}"
    )

    # Build a checkpoint path so a crashed run can resume instead of
    # starting from scratch. Deleted on successful completion below.
    model_slug = model.replace("/", "_").replace(":", "_")
    ckpt_suffix = f"_{run_id}" if run_id else ""
    checkpoint_path = (
        output_dir / "runs" / f".checkpoint_{model_slug}{ckpt_suffix}.jsonl"
    )
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

    if scenario == "bugfix":
        from embedeval.bugfix import run_bugfix_benchmark

        results = run_bugfix_benchmark(
            cases_dir=cases_dir,
            model=model,
            filters=filters,
            include_private=include_private,
        )
    else:
        extra_dirs = [private_cases] if private_cases else None
        try:
            results = run_benchmark(
                cases_dir=cases_dir,
                model=model,
                filters=filters,
                attempts=attempts,
                feedback_rounds=feedback_rounds,
                include_private=include_private,
                extra_cases_dirs=extra_dirs,
                checkpoint_path=checkpoint_path,
                context_pack=context_pack_text,
            )
        except BenchmarkAbortedError as exc:
            typer.echo(
                f"Error: run stopped: {exc}\nNothing was published. Fix the cause "
                f"and repeat the command; it resumes from {checkpoint_path}.",
                err=True,
            )
            raise typer.Exit(code=1) from exc

    if not results:
        typer.echo("No results generated.")
        raise typer.Exit(code=1)

    from embedeval.test_tracker import ContextPackMismatchError

    try:
        json_path, leaderboard_path, run_dir, guide_path = publish_run_results(
            results=results,
            model=model,
            cases_dir=cases_dir,
            output_dir=output_dir,
            case_dir_map=case_dir_map,
            private_cases=private_cases,
            run_id=run_id,
            scenario=scenario,
            attempts=attempts,
            context_pack_hash=context_pack_hash,
        )
    except ContextPackMismatchError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Clean checkpoint — run succeeded, all data is persisted.
    if checkpoint_path.is_file():
        checkpoint_path.unlink()
        logger.info("Checkpoint removed: %s", checkpoint_path)

    invalid = [r for r in results if r.invalid_reason is not None]
    if invalid:
        typer.echo(
            f"Warning: {len(invalid)} sample(s) had no graded answer and are left "
            f"out of the score (first: {invalid[0].case_id}: "
            f"{invalid[0].invalid_reason}). Repeat them with --retest-only.",
            err=True,
        )
    refused = [r.case_id for r in results if r.refused]
    if refused:
        typer.echo(f"Refused by the model (scored as failures): {', '.join(refused)}")

    typer.echo(f"Results: {json_path}")
    typer.echo(f"Leaderboard: {leaderboard_path}")
    typer.echo(f"Detailed: {run_dir}/")
    typer.echo(f"Tracker: {output_dir / 'test_tracker.json'}")
    if guide_path:
        typer.echo(f"Safe guide: {guide_path}")


def publish_run_results(
    *,
    results: list["EvalResult"],
    model: str,
    cases_dir: Path,
    output_dir: Path,
    case_dir_map: dict[str, Path],
    private_cases: Path | None = None,
    run_id: str | None = None,
    scenario: str = "generation",
    attempts: int = 1,
    context_pack_hash: str | None = None,
) -> tuple[Path, Path, Path, Path | None]:
    """Score `results` and write every published artifact for a run.

    Shared by `run` and scripts/rescore_run.py so a re-scored run lands in the
    same shape as a freshly generated one: per-model results JSON, leaderboard,
    run archive, per-check metrics, failure report, tracker, TEST_RESULTS.md
    and the safe guide.

    Returns (json_path, leaderboard_path, run_dir, guide_path).
    Raises ContextPackMismatchError if the tracker was built with a different
    context pack than this run.
    """
    # Merge with tracker history so the leaderboard/safe-guide reflect the
    # comprehensive per-model state, not just this run's (possibly partial)
    # slice. --retest-only runs would otherwise clobber LEADERBOARD.md
    # with the 3-case view.
    from embedeval.runner import discover_cases as _discover
    from embedeval.scorer import score as score_results
    from embedeval.test_tracker import (
        generate_results_doc,
        load_tracker,
        save_tracker,
        update_tracker,
    )
    from embedeval.verification import classify_case

    prior_tracker = load_tracker(output_dir)
    discovered = list(_discover(cases_dir))
    if private_cases:
        discovered.extend(_discover(private_cases))
    all_cases_meta = {meta.id: meta for _, meta in discovered}
    case_levels = {meta.id: classify_case(case_dir) for case_dir, meta in discovered}

    comprehensive_results = _build_comprehensive_results(
        results, prior_tracker, model, all_cases_meta, case_levels
    )

    report = score_results(comprehensive_results)
    report.scenario = scenario
    report.n_samples_per_case = attempts

    from embedeval.reporter import (
        generate_failure_report,
        generate_json,
        generate_leaderboard,
        generate_per_check_metrics,
        generate_run_archive,
        generate_safe_guide,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{model}-results.json"
    generate_json(report, json_path)

    # Leaderboard needs every known model, not just the one that just ran,
    # otherwise a Sonnet-only invocation wipes Haiku off the page.
    leaderboard_reports = [report]
    # Raw EvalResults per model — REQ-04 per-check metrics need them.
    results_by_model: dict[str, list[EvalResult]] = {model: comprehensive_results}
    for other_model, other_merged, other_report in _tracker_model_reports(
        prior_tracker, all_cases_meta, case_levels, scenario, skip_model=model
    ):
        leaderboard_reports.append(other_report)
        results_by_model[other_model] = other_merged

    leaderboard_path = output_dir / "LEADERBOARD.md"
    generate_leaderboard(leaderboard_reports, leaderboard_path)

    run_dir = generate_run_archive(
        comprehensive_results, report, output_dir, model, run_id=run_id
    )

    # REQ-04: emit per-(TC, check, model) metrics for external consumers
    # (Hiloop's interop.leaderboard, per-rule severity auto-assignment).
    # JSON goes into the run-scoped archive so n=3 invocations produce
    # three artifacts rather than silently overwriting each other; the
    # markdown summary stays at the flat root for human browsing and
    # mirrors LEADERBOARD.md's placement.
    generate_per_check_metrics(
        results_by_model,
        output_json=run_dir / "per_check_metrics.json",
        output_md=output_dir / "LEADERBOARD_PER_CHECK.md",
        run_id=run_id,
    )
    # Failure report still lists just this run's failures — the archive
    # has the full picture, but the one-page report is most useful as
    # "what broke in *this* invocation".
    generate_failure_report(results, run_dir / "report.md", model)

    # Update tracker after building comprehensive_results so the "prior"
    # snapshot used for merging reflects the state *before* this run.
    tracker = update_tracker(
        prior_tracker,
        results,
        cases_dir,
        model,
        case_dir_map=case_dir_map,
        context_pack_hash=context_pack_hash,
    )
    save_tracker(tracker, output_dir)
    generate_results_doc(
        tracker,
        output_dir / "TEST_RESULTS.md",
        cases_dir,
        case_dir_map=case_dir_map,
    )

    # Generate safe guide from all available runs
    guide_path = generate_safe_guide(output_dir)

    return json_path, leaderboard_path, run_dir, guide_path


@app.command(name="context-compare")
def context_compare_cmd(
    bare: Annotated[
        Path,
        typer.Option("--bare", help="output_dir of the no-pack baseline run"),
    ],
    expert: Annotated[
        Path,
        typer.Option(
            "--expert",
            help="output_dir of the run with --context-pack expert",
        ),
    ],
    team: Annotated[
        Optional[Path],
        typer.Option(
            "--team", help="output_dir of the run with --context-pack <team file>"
        ),
    ] = None,
    model: Annotated[
        Optional[str],
        typer.Option(
            "--model",
            help="Model to compare. Required when trackers contain multiple models.",
        ),
    ] = None,
    output_json: Annotated[
        Optional[Path],
        typer.Option("--output-json", help="Write the comparison report to JSON"),
    ] = None,
    include_team_effect: Annotated[
        bool,
        typer.Option(
            "--include-team-effect",
            help=(
                "Also classify bare→team per-case effect in JSON output. "
                "Default off — bare→expert is the dominant question."
            ),
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Compare benchmark runs across context packs (Context Quality Mode)."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.context_compare import (
        compare_runs,
        format_comparison_table,
    )

    if include_team_effect and team is None:
        typer.echo(
            "Error: --include-team-effect requires --team",
            err=True,
        )
        raise typer.Exit(code=1)

    try:
        report = compare_runs(
            bare_dir=bare,
            expert_dir=expert,
            team_dir=team,
            model=model,
            include_team_effect=include_team_effect,
        )
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(format_comparison_table(report))

    if output_json:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(
            report.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        typer.echo(f"\nJSON: {output_json}")


@app.command(name="context-diagnose")
def context_diagnose_cmd(
    team: Annotated[
        Path,
        typer.Option("--team", help="output_dir of the team's CLAUDE.md run"),
    ],
    expert: Annotated[
        Path,
        typer.Option(
            "--expert",
            help="output_dir of the run with --context-pack expert",
        ),
    ],
    model: Annotated[
        Optional[str],
        typer.Option(
            "--model",
            help="Model to diagnose. Required when trackers contain multiple models.",
        ),
    ] = None,
    gap_threshold: Annotated[
        float,
        typer.Option(
            "--gap-threshold",
            help=(
                "Percentage-point gap above which a category is flagged "
                "as needing CLAUDE.md coverage."
            ),
        ),
    ] = DEFAULT_GAP_THRESHOLD_PP,
    output_json: Annotated[
        Optional[Path],
        typer.Option(
            "--output-json",
            help="Write the full CoverageDiagnosis payload to JSON",
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Diagnose which FAILURE-FACTORS categories the team's CLAUDE.md
    fails to cover, comparing against the expert pack's ceiling. Lists
    High-strength factor IDs per flagged category as action pointers.
    """
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)
    else:
        # Ensure `logger.warning` from context_diagnose surfaces on
        # stderr even without --verbose; otherwise the unmapped-check
        # warning is silently dropped in the default WARNING config.
        logging.basicConfig(level=logging.WARNING, force=True)

    from embedeval.context_diagnose import (
        diagnose_coverage,
        format_diagnosis,
    )

    try:
        diagnosis = diagnose_coverage(
            team_dir=team,
            expert_dir=expert,
            model=model,
            gap_threshold_pp=gap_threshold,
        )
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(format_diagnosis(diagnosis))

    if output_json:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(
            diagnosis.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        typer.echo(f"\nJSON: {output_json}")


@app.command(name="harmful-inspect")
def harmful_inspect_cmd(
    bare: Annotated[
        Path,
        typer.Option("--bare", help="output_dir of the no-pack baseline run"),
    ],
    expert: Annotated[
        Path,
        typer.Option(
            "--expert",
            help="output_dir of the run whose pack may have regressed cases",
        ),
    ],
    model: Annotated[
        Optional[str],
        typer.Option(
            "--model",
            help="Model to inspect. Required when trackers contain multiple models.",
        ),
    ] = None,
    output_json: Annotated[
        Optional[Path],
        typer.Option(
            "--output-json",
            help="Write per-case classifications to JSON",
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Classify harmful cases (bare pass → expert fail) as likely
    brittleness or likely real regression, using L0-L4 failure layer
    heuristics. Answers "should I edit the pack or the checks?".
    """
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.harmful_inspect import (
        format_harmful_table,
        inspect_harmful,
    )

    try:
        cases = inspect_harmful(bare_dir=bare, expert_dir=expert, model=model)
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(format_harmful_table(cases))

    if output_json:
        import json as _json

        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(
            _json.dumps([hc.model_dump(mode="json") for hc in cases], indent=2) + "\n",
            encoding="utf-8",
        )
        typer.echo(f"\nJSON: {output_json}")


@app.command()
def validate(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    category: Annotated[
        Optional[str],
        typer.Option("--category", "-c", help="Filter by category"),
    ] = None,
    sdk: Annotated[
        Optional[str],
        typer.Option(
            "--sdk",
            help=(
                "Filter by SDK bucket (comma-separated): zephyr, "
                "embedded-linux, freertos, esp-idf, stm32-hal"
            ),
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Validate reference solutions for cases."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.runner import Filters, discover_cases, filter_cases

    cases = discover_cases(cases_dir)
    _filters = Filters()
    if category:
        _filters.categories = [CaseCategory(category)]
    if sdk:
        _filters.sdks = _parse_sdk_filter(sdk)
    if _filters.categories or _filters.sdks:
        cases = filter_cases(cases, _filters)

    if not cases:
        typer.echo("No cases found.")
        raise typer.Exit(code=1)

    from embedeval.evaluator import evaluate

    passed_count = 0
    failed_count = 0

    for case_dir, meta in cases:
        ref_file = case_dir / "reference" / "main.c"
        if not ref_file.is_file():
            typer.echo(f"  SKIP {meta.id}: no reference solution")
            continue

        ref_code = ref_file.read_text(encoding="utf-8")
        result = evaluate(case_dir=case_dir, generated_code=ref_code, model="reference")

        if result.passed:
            typer.echo(f"  PASS {meta.id}")
            passed_count += 1
        else:
            typer.echo(f"  FAIL {meta.id} (layer {result.failed_at_layer})")
            failed_count += 1

    typer.echo(f"\nValidation: {passed_count} passed, {failed_count} failed")


@app.command(name="validate-metadata")
def validate_metadata(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Validate metadata consistency across all cases."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.runner import discover_cases

    cases = discover_cases(cases_dir)
    if not cases:
        typer.echo("No cases found.")
        raise typer.Exit(code=1)

    warnings: list[str] = []
    for case_dir, meta in cases:
        board = meta.build_board or "native_sim"
        has_cmake = (case_dir / "CMakeLists.txt").is_file()

        # Warn: compilable board target but no CMakeLists.txt
        # and l1_skip not set — possibly misconfigured
        if not meta.l1_skip and not has_cmake and board == "native_sim":
            warnings.append(
                f"  WARN {meta.id}: no CMakeLists.txt and "
                f"l1_skip not set (non-compilable case?)"
            )

        # Warn: compilable case without l1_skip should have
        # reference solution
        if has_cmake and not meta.l1_skip:
            ref = case_dir / "reference" / "main.c"
            if not ref.is_file():
                warnings.append(
                    f"  WARN {meta.id}: compilable case "
                    f"(CMakeLists.txt) but no reference/main.c"
                )

    # Summary by category
    from collections import defaultdict

    by_cat: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "total": 0,
            "l1_skip": 0,
            "l2_skip": 0,
            "hw_board": 0,
        }
    )
    for _, meta in cases:
        cat = meta.category.value
        by_cat[cat]["total"] += 1
        if meta.l1_skip:
            by_cat[cat]["l1_skip"] += 1
        if meta.l2_skip:
            by_cat[cat]["l2_skip"] += 1
        board = meta.build_board or "native_sim"
        if board != "native_sim":
            by_cat[cat]["hw_board"] += 1

    typer.echo("Category Layer Applicability:\n")
    typer.echo(
        f"  {'Category':<20s} {'Total':>5s}  "
        f"{'L1 Skip':>7s} {'L2 Skip':>7s} {'HW Board':>8s}"
    )
    typer.echo(f"  {'─' * 20} {'─' * 5}  {'─' * 7} {'─' * 7} {'─' * 8}")
    for cat in sorted(by_cat):
        c = by_cat[cat]
        typer.echo(
            f"  {cat:<20s} {c['total']:>5d}  "
            f"{c['l1_skip']:>7d} {c['l2_skip']:>7d} "
            f"{c['hw_board']:>8d}"
        )

    if warnings:
        typer.echo(f"\nWarnings ({len(warnings)}):")
        for w in warnings:
            typer.echo(w)
    else:
        typer.echo("\nNo metadata warnings.")

    typer.echo(
        f"\nTotal: {len(cases)} cases, "
        f"{sum(c['l1_skip'] for c in by_cat.values())} l1_skip, "
        f"{sum(c['l2_skip'] for c in by_cat.values())} l2_skip"
    )


@app.command()
def report(
    results_dir: Annotated[
        Path,
        typer.Option("--results", help="Directory containing result JSON files"),
    ] = Path("results"),
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Output leaderboard path"),
    ] = Path("LEADERBOARD.md"),
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Generate leaderboard from existing results."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.models import BenchmarkReport
    from embedeval.reporter import generate_leaderboard

    json_files = sorted(results_dir.glob("*.json"))
    if not json_files:
        typer.echo(f"No JSON results found in {results_dir}")
        raise typer.Exit(code=1)

    reports: list[BenchmarkReport] = []
    for jf in json_files:
        data = json.loads(jf.read_text(encoding="utf-8"))
        reports.append(BenchmarkReport(**data))

    generate_leaderboard(reports, output)
    typer.echo(f"Leaderboard written to {output}")


@app.command(name="categories")
def list_categories(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
) -> None:
    """List available categories with case counts."""
    from collections import Counter

    from embedeval.runner import discover_cases

    cases = discover_cases(cases_dir)
    if not cases:
        typer.echo("No cases found.")
        raise typer.Exit(code=0)

    from embedeval.verification import classify_case, is_executed

    cat_counts: Counter[str] = Counter()
    diff_counts: dict[str, Counter[str]] = {}
    executed_counts: Counter[str] = Counter()
    level_counts: Counter[str] = Counter()
    for case_dir, meta in cases:
        cat = meta.category.value
        cat_counts[cat] += 1
        diff_counts.setdefault(cat, Counter())[meta.difficulty.value] += 1
        level = classify_case(case_dir)
        level_counts[level.value] += 1
        if is_executed(level):
            executed_counts[cat] += 1

    typer.echo(f"{len(cat_counts)} categories, {len(cases)} total cases:\n")
    typer.echo(
        f"  {'Category':<20s} {'Cases':>5s}  {'Easy':>4s} {'Med':>4s} {'Hard':>4s}"
        f"  {'Run':>4s}"
    )
    typer.echo(f"  {'─' * 20} {'─' * 5}  {'─' * 4} {'─' * 4} {'─' * 4}  {'─' * 4}")
    for cat in sorted(cat_counts):
        dc = diff_counts[cat]
        typer.echo(
            f"  {cat:<20s} {cat_counts[cat]:>5d}"
            f"  {dc.get('easy', 0):>4d} {dc.get('medium', 0):>4d}"
            f"  {dc.get('hard', 0):>4d}  {executed_counts.get(cat, 0):>4d}"
        )
    typer.echo("\n  Run = cases executed on native_sim (verification level D/E).")
    typer.echo(
        "  Verification levels: "
        + ", ".join(f"{name} {level_counts[name]}" for name in sorted(level_counts))
    )


@app.command()
def agent(
    model: Annotated[
        str,
        typer.Argument(help="LLM model identifier"),
    ],
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", "-d", help="Path to cases directory"),
    ] = Path("cases"),
    max_turns: Annotated[
        int,
        typer.Option("--max-turns", "-t", help="Maximum agent turns per case"),
    ] = 5,
    category: Annotated[
        Optional[list[str]],
        typer.Option("--category", "-c", help="Filter by category (repeatable)"),
    ] = None,
    sdk: Annotated[
        Optional[str],
        typer.Option(
            "--sdk",
            help=(
                "Filter by SDK bucket (comma-separated): zephyr, "
                "embedded-linux, freertos, esp-idf, stm32-hal"
            ),
        ),
    ] = None,
    context_pack: Annotated[
        Optional[str],
        typer.Option(
            "--context-pack",
            help=(
                "Run-wide context prepended to every turn. Path to a file, "
                "or 'expert' for the bundled pack. "
                "See docs/CONTEXT-QUALITY-MODE.md."
            ),
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Run benchmark in multi-turn agent mode with error feedback."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.agent import evaluate_agent
    from embedeval.runner import Filters, discover_cases, filter_cases

    # Agent mode does not write to a tracker, so no hash-mismatch
    # enforcement is needed; just resolve and load the pack content.
    context_pack_text: str | None = None
    if context_pack is not None:
        from embedeval.context_pack import resolve_context_pack

        try:
            pack_path = resolve_context_pack(context_pack)
            context_pack_text = pack_path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        if not context_pack_text.strip():
            typer.echo(
                f"Error: context pack file is empty or whitespace-only: {pack_path}",
                err=True,
            )
            raise typer.Exit(code=1)
        typer.echo(f"Context pack: {pack_path.name} ({len(context_pack_text)} chars)")

    cases = discover_cases(cases_dir)
    filters = Filters()
    if category:
        filters.categories = [CaseCategory(c) for c in category]
    if sdk:
        filters.sdks = _parse_sdk_filter(sdk)
    cases = filter_cases(cases, filters)

    if not cases:
        typer.echo("No cases found.")
        raise typer.Exit(code=1)

    typer.echo(
        f"Agent mode: model={model}, max_turns={max_turns}, cases={len(cases)}\n"
    )

    from embedeval.runner import _load_prompt

    passed = 0
    failed = 0
    for case_dir, meta in cases:
        prompt = _load_prompt(case_dir)
        result = evaluate_agent(
            case_dir=case_dir,
            model=model,
            prompt=prompt,
            max_turns=max_turns,
            context_pack=context_pack_text,
        )
        status = "PASS" if result.passed else "FAIL"
        turns_info = f"turn {result.turns_used}/{result.max_turns}"
        typer.echo(f"  [{status}] {meta.id:30s} ({turns_info})")
        if result.passed:
            passed += 1
        else:
            failed += 1

    total = passed + failed
    pass_rate = passed / total if total > 0 else 0.0
    typer.echo(f"\nAgent results: {passed}/{total} passed ({pass_rate:.1%})")


@app.command()
def guide(
    results_dir: Annotated[
        Path,
        typer.Option("--results", help="Directory containing result JSON files"),
    ] = Path("results"),
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Output Safety Guide path"),
    ] = Path("SAFETY-GUIDE.md"),
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Generate LLM Embedded Code Safety Guide from benchmark results."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    import json

    from embedeval.models import EvalResult
    from embedeval.safety_guide import generate_safety_guide

    # Load results from run archive detail files
    all_results: list[EvalResult] = []
    for run_dir in sorted(results_dir.glob("runs/*")):
        details_dir = run_dir / "details"
        if not details_dir.is_dir():
            continue
        for detail_file in sorted(details_dir.glob("*.json")):
            try:
                data = json.loads(detail_file.read_text(encoding="utf-8"))
                all_results.append(EvalResult(**data))
            except Exception:
                continue

    if not all_results:
        typer.echo("No benchmark results found. Run a benchmark first.")
        raise typer.Exit(code=1)

    generate_safety_guide(all_results, output)
    typer.echo(f"Safety Guide written to {output}")


@app.command()
def sensitivity(
    model: Annotated[
        str,
        typer.Argument(help="LLM model identifier"),
    ],
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    sample: Annotated[
        int,
        typer.Option("--sample", "-s", help="Number of cases to sample (0=all)"),
    ] = 30,
    variants: Annotated[
        int,
        typer.Option("--variants", "-n", help="Number of prompt variants per case"),
    ] = 3,
    seed: Annotated[
        int,
        typer.Option("--seed", help="Random seed for reproducible sampling"),
    ] = 42,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """Run prompt sensitivity analysis to measure benchmark robustness."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.sensitivity import run_sensitivity_analysis

    typer.echo(
        f"Sensitivity analysis: model={model}, sample={sample}, "
        f"variants={variants}, seed={seed}"
    )
    report = run_sensitivity_analysis(
        cases_dir=cases_dir,
        model=model,
        sample_size=sample,
        variants_per_case=variants,
        seed=seed,
    )

    typer.echo(f"\nAvg robustness: {report.avg_robustness:.1%}")
    typer.echo(f"Cases analyzed: {report.total_cases}")

    if report.most_sensitive:
        typer.echo("\nMost sensitive cases:")
        for cid in report.most_sensitive:
            case = next(c for c in report.cases if c.case_id == cid)
            typer.echo(f"  {cid}: robustness={case.robustness:.0%}")

    if report.most_robust:
        typer.echo(f"\nMost robust cases ({len(report.most_robust)}):")
        for cid in report.most_robust[:3]:
            typer.echo(f"  {cid}: robustness=100%")


@app.command(name="refresh-tracker")
def refresh_tracker(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    results_dir: Annotated[
        Path,
        typer.Option("--results", help="Results directory with tracker"),
    ] = Path("results"),
) -> None:
    """Refresh test tracker after TC changes (used by /wrapup)."""
    from embedeval.test_tracker import (
        detect_changed_cases_from_git,
        generate_results_doc,
        load_tracker,
        mark_cases_changed,
        save_tracker,
    )

    tracker = load_tracker(results_dir)
    if not tracker.results:
        typer.echo("No test results tracked yet.")
        raise typer.Exit(code=0)

    changed = detect_changed_cases_from_git(cases_dir)
    if not changed:
        typer.echo("No cases changed in last commit.")
    else:
        n = mark_cases_changed(tracker, changed, cases_dir)
        save_tracker(tracker, results_dir)
        typer.echo(f"Marked {n} case/model pairs for retest: {', '.join(changed)}")

    generate_results_doc(tracker, results_dir / "TEST_RESULTS.md", cases_dir)
    typer.echo("TEST_RESULTS.md refreshed.")


@app.command(name="leaderboard")
def rebuild_leaderboard(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    private_cases: Annotated[
        Optional[Path],
        typer.Option("--private-cases", help="Private held-out cases directory"),
    ] = None,
    results_dir: Annotated[
        Path,
        typer.Option("--results", help="Results directory with tracker"),
    ] = Path("results"),
) -> None:
    """Rebuild LEADERBOARD.md from the tracker, without running any model.

    Every tracked model is re-scored from its stored verdicts against the
    current case set, so report-side changes (such as verification levels)
    reach models whose generations are no longer available.
    """
    from embedeval.reporter import generate_leaderboard
    from embedeval.runner import discover_cases
    from embedeval.test_tracker import load_tracker
    from embedeval.verification import classify_case

    tracker = load_tracker(results_dir)
    if not tracker.results:
        typer.echo("No test results tracked yet.")
        raise typer.Exit(code=1)

    discovered = list(discover_cases(cases_dir))
    if private_cases:
        discovered.extend(discover_cases(private_cases))
    all_cases_meta = {meta.id: meta for _, meta in discovered}
    case_levels = {meta.id: classify_case(case_dir) for case_dir, meta in discovered}

    reports = [
        report
        for _name, _merged, report in _tracker_model_reports(
            tracker, all_cases_meta, case_levels, scenario="generation"
        )
    ]
    if not reports:
        typer.echo("No tracked model has results for the current cases.")
        raise typer.Exit(code=1)
    output = results_dir / "LEADERBOARD.md"
    generate_leaderboard(reports, output)
    typer.echo(f"Leaderboard rebuilt for {len(reports)} models: {output}")


@app.command(name="list")
def list_cases(
    cases_dir: Annotated[
        Path,
        typer.Option("--cases", help="Path to cases directory"),
    ] = Path("cases"),
    category: Annotated[
        Optional[str],
        typer.Option("--category", "-c", help="Filter by category"),
    ] = None,
    difficulty: Annotated[
        Optional[str],
        typer.Option("--difficulty", "-d", help="Filter by difficulty"),
    ] = None,
    sdk: Annotated[
        Optional[str],
        typer.Option(
            "--sdk",
            help=(
                "Filter by SDK bucket (comma-separated): zephyr, "
                "embedded-linux, freertos, esp-idf, stm32-hal"
            ),
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose logging"),
    ] = False,
) -> None:
    """List available benchmark cases."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG, force=True)

    from embedeval.runner import Filters, discover_cases, filter_cases

    cases = discover_cases(cases_dir)
    filters = Filters()
    if category:
        filters.categories = [CaseCategory(category)]
    if difficulty:
        filters.difficulties = [DifficultyTier(difficulty)]
    if sdk:
        filters.sdks = _parse_sdk_filter(sdk)

    cases = filter_cases(cases, filters)

    if not cases:
        typer.echo("No cases found.")
        raise typer.Exit(code=0)

    from embedeval.verification import classify_case

    typer.echo(f"Found {len(cases)} cases:\n")
    for case_dir, meta in cases:
        level = classify_case(case_dir)
        typer.echo(
            f"  [{meta.difficulty.value:6s}] {meta.id:20s} "
            f"{meta.sdk.value:15s} {meta.category.value:15s} "
            f"{level.value:15s} — {meta.title}"
        )
