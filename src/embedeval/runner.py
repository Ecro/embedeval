"""EmbedEval benchmark runner."""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

from embedeval.evaluator import evaluate, missing_images
from embedeval.llm_client import ModelRefusalError, call_model
from embedeval.models import (
    CaseCategory,
    CaseMetadata,
    CaseTier,
    CheckDetail,
    DifficultyTier,
    EvalPlatform,
    EvalResult,
    LayerResult,
    Sdk,
    TokenUsage,
    Visibility,
)

# Directory names under cases/ that map to SDK buckets.
_SDK_BUCKET_DIRS: frozenset[str] = frozenset(sdk.value for sdk in Sdk)

logger = logging.getLogger(__name__)

# A signed-out CLI, an exhausted quota or a missing Docker image fails every
# sample the same way; stop instead of walking through the whole case set.
MAX_INVALID_STREAK = 10


class BenchmarkAbortedError(RuntimeError):
    """The run stopped early because the harness, not the model, is failing."""


@dataclass
class Filters:
    """Filtering criteria for benchmark case selection."""

    categories: list[CaseCategory] = field(default_factory=list)
    difficulties: list[DifficultyTier] = field(default_factory=list)
    tiers: list[CaseTier] = field(default_factory=list)
    sdks: list[Sdk] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    visibility: Visibility | None = None
    # ISO date string; only include cases created after this date
    after_date: str | None = None
    case_ids: list[str] | None = None  # explicit case ID whitelist (for retest-only)


def iter_case_dirs(cases_root: Path) -> list[Path]:
    """Yield every case directory under ``cases_root`` in sorted order.

    Understands both the 2-level SDK-bucket layout
    (``cases/<sdk>/<case-id>/``) and, transitionally, the 1-level flat
    layout. A directory counts as a case dir if it contains a
    ``metadata.yaml``. Used by migration/audit scripts that iterate raw
    paths rather than going through ``discover_cases`` (which parses
    metadata and would drop malformed entries).
    """
    if not cases_root.is_dir():
        return []
    out: list[Path] = []
    for entry in sorted(cases_root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name in _SDK_BUCKET_DIRS:
            for case_dir in sorted(entry.iterdir()):
                if case_dir.is_dir() and (case_dir / "metadata.yaml").is_file():
                    out.append(case_dir)
        elif (entry / "metadata.yaml").is_file():
            out.append(entry)
    return out


def load_case_metadata(case_dir: Path) -> CaseMetadata | None:
    """Load case metadata from a case directory's metadata.yaml.

    Args:
        case_dir: Path to the case directory.

    Returns:
        CaseMetadata if valid, None if metadata is missing or invalid.
    """
    metadata_file = case_dir / "metadata.yaml"
    if not metadata_file.is_file():
        logger.warning("No metadata.yaml in %s", case_dir)
        return None

    try:
        raw = yaml.safe_load(metadata_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning("Invalid metadata format in %s", case_dir)
            return None
        return CaseMetadata(**raw)
    except Exception as exc:
        logger.warning("Failed to parse metadata in %s: %s", case_dir, exc)
        return None


def discover_cases(cases_dir: Path) -> list[tuple[Path, CaseMetadata]]:
    """Discover all valid case directories under cases_dir.

    Expected layout: ``cases/<sdk>/<case-id>/metadata.yaml`` (2 levels).
    During the SDK-bucket migration transition we also accept the legacy
    1-level layout ``cases/<case-id>/metadata.yaml`` and emit a warning so
    stragglers surface at runtime.

    Args:
        cases_dir: Root directory containing SDK bucket subdirectories.

    Returns:
        List of (case_dir, metadata) tuples for valid cases.
    """
    if not cases_dir.is_dir():
        logger.warning("Cases directory does not exist: %s", cases_dir)
        return []

    cases: list[tuple[Path, CaseMetadata]] = []
    for entry in sorted(cases_dir.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name in _SDK_BUCKET_DIRS:
            # SDK bucket — descend one level.
            for case_dir in sorted(entry.iterdir()):
                if not case_dir.is_dir():
                    continue
                metadata = load_case_metadata(case_dir)
                if metadata is not None:
                    cases.append((case_dir, metadata))
        elif (entry / "metadata.yaml").is_file():
            # Legacy flat layout — warn but still load.
            logger.warning(
                "Case %s found at legacy flat location; expected cases/<sdk>/%s/",
                entry,
                entry.name,
            )
            metadata = load_case_metadata(entry)
            if metadata is not None:
                cases.append((entry, metadata))

    logger.info("Discovered %d cases in %s", len(cases), cases_dir)
    return cases


def filter_cases(
    cases: list[tuple[Path, CaseMetadata]],
    filters: Filters,
) -> list[tuple[Path, CaseMetadata]]:
    """Filter cases by category, difficulty, and tags.

    Args:
        cases: List of (case_dir, metadata) tuples.
        filters: Filtering criteria.

    Returns:
        Filtered list of cases.
    """
    filtered: list[tuple[Path, CaseMetadata]] = []
    for case_dir, meta in cases:
        if filters.case_ids is not None and meta.id not in filters.case_ids:
            continue
        if filters.categories and meta.category not in filters.categories:
            continue
        if filters.difficulties and meta.difficulty not in filters.difficulties:
            continue
        if filters.tiers and meta.tier not in filters.tiers:
            continue
        if filters.sdks and meta.sdk not in filters.sdks:
            continue
        if filters.tags and not any(tag in meta.tags for tag in filters.tags):
            continue
        if filters.visibility is not None and meta.visibility != filters.visibility:
            continue
        if filters.after_date and meta.created_date:
            try:
                from datetime import date as _date

                _date.fromisoformat(filters.after_date)
                _date.fromisoformat(meta.created_date)
            except ValueError:
                pass  # skip filter on invalid format
            else:
                if meta.created_date <= filters.after_date:
                    continue
        filtered.append((case_dir, meta))

    logger.info(
        "Filtered %d -> %d cases",
        len(cases),
        len(filtered),
    )
    return filtered


def _load_prompt(case_dir: Path) -> str:
    """Load the prompt file from a case directory."""
    prompt_file = case_dir / "prompt.md"
    if prompt_file.is_file():
        return prompt_file.read_text(encoding="utf-8")

    prompt_txt = case_dir / "prompt.txt"
    if prompt_txt.is_file():
        return prompt_txt.read_text(encoding="utf-8")

    return f"Generate Zephyr RTOS code for case: {case_dir.name}"


def _collect_context_files(case_dir: Path) -> list[str]:
    """Collect context files from the case directory."""
    context_dir = case_dir / "context"
    if not context_dir.is_dir():
        return []
    return [str(f) for f in sorted(context_dir.iterdir()) if f.is_file()]


def _target_board(meta: CaseMetadata) -> str | None:
    """The board a Zephyr case is built, configured or judged on.

    ``build_board`` for programs; the ``kconfig_check``/``devicetree_check``
    board for fragments (their L1 configures that board); ``native_sim``
    otherwise. Non-Zephyr cases have no Zephyr board, so None.
    """
    if meta.sdk != "zephyr":
        return None
    if meta.build_board:
        return meta.build_board
    if meta.devicetree_check is not None:
        return meta.devicetree_check.board
    if meta.kconfig_check is not None:
        return meta.kconfig_check.board
    return "native_sim"


def _inject_board_target(prompt: str, meta: CaseMetadata) -> str:
    """Inject build target board information into the prompt.

    Adds a target board line so the LLM knows which board to write code for.
    Until 2026-12 every case got one, defaulting to ``native_sim`` — including
    Linux/ESP-IDF/STM32 HAL cases and Kconfig fragments judged on nRF or STM32
    boards, whose prompts it contradicted.
    """
    line = _target_line(meta)
    if line is None:
        return prompt
    return prompt.rstrip() + "\n\n" + line + "\n"


# The release in the embedeval-zephyr image (Dockerfile ARG ZEPHYR_VERSION).
# Prompts must name it: answers otherwise reach for newer APIs and symbols
# (``mqtt_disconnect``'s 4.2 signature, 4.3's ``CONFIG_PSA_CRYPTO``).
ZEPHYR_VERSION = "4.1.0"


def _target_line(meta: CaseMetadata) -> str | None:
    """The target statement appended to a case's prompt, if any.

    Zephyr: the board and the Zephyr release. ESP-IDF: the chip and the SDK release
    the answer is built against. STM32: the chip, HAL and FreeRTOS releases and what
    the build environment already provides (SysTick, FreeRTOSConfig.h). Prompts that
    leave the version open get answers written for a newer API (Zephyr 4.2's
    ``mqtt_disconnect`` against the pinned 4.1 image, 2026-12-08).
    """
    if meta.sdk == "esp-idf":
        from embedeval import esp_idf

        chip = esp_idf.target_for(meta.build_board)
        return f"Target: {chip.upper()}, ESP-IDF {esp_idf.ESP_IDF_VERSION}"
    if meta.platform == EvalPlatform.STM32_HAL:
        from embedeval import stm32

        return stm32.target_line(freertos=meta.sdk == "freertos")
    board = _target_board(meta)
    if board is None:
        return None
    return f"Target board: {board}, Zephyr {ZEPHYR_VERSION}"


def _make_error_result(
    meta: CaseMetadata,
    model: str,
    attempt: int,
    exc: BaseException,
) -> EvalResult:
    """Synthesize an EvalResult for a sample that produced no graded answer.

    A refusal is the model's own behaviour and scores as FAIL@L0. Anything
    else (rate limit, timeout, answer served by another model, missing Docker
    image, crash in a check) is recorded as invalid: until 2026-12-22 these
    counted as model failures too.
    """
    error_msg = f"{type(exc).__name__}: {exc}"
    refused = isinstance(exc, ModelRefusalError)
    result = EvalResult(
        case_id=meta.id,
        category=meta.category,
        sdk=meta.sdk,
        model=model,
        attempt=attempt,
        generated_code="",
        layers=[
            LayerResult(
                layer=0,
                name="static_analysis",
                passed=False,
                details=[
                    CheckDetail(
                        check_name="model_refusal" if refused else "llm_call",
                        passed=False,
                        expected="LLM response",
                        actual=error_msg[:500],
                        check_type="llm_error",
                    )
                ],
                error=error_msg[:500],
                duration_seconds=0.0,
            )
        ],
        failed_at_layer=0,
        passed=False,
        total_score=0.0,
        duration_seconds=0.0,
        token_usage=TokenUsage(
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
        ),
        cost_usd=0.0,
        invalid_reason=None if refused else error_msg[:500],
        refused=refused,
        task_format=meta.task_format,
    )
    result.tier = meta.tier
    result.reasoning_types = meta.reasoning_types
    return result


def _load_checkpoint(path: Path) -> dict[tuple[str, int], EvalResult]:
    """Load previously completed results from a JSONL checkpoint file.

    Returns a mapping of (case_id, attempt) -> EvalResult for samples already
    evaluated in a prior (interrupted) invocation. Invalid samples are left
    out, so resuming runs them again.
    """
    if not path.is_file():
        return {}
    completed: dict[tuple[str, int], EvalResult] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
            result = EvalResult.model_validate(data)
            if result.invalid_reason is None:
                completed[(result.case_id, result.attempt)] = result
        except Exception as exc:  # noqa: BLE001
            logger.warning("Ignoring bad checkpoint line: %s", exc)
    logger.info(
        "Loaded %d completed sample(s) from checkpoint %s",
        len(completed),
        path,
    )
    return completed


def _append_checkpoint(path: Path, result: EvalResult) -> None:
    """Append one EvalResult as a single JSONL line to the checkpoint."""
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result.model_dump(mode="json"), ensure_ascii=False))
        f.write("\n")


def _run_single_case(
    *,
    meta: CaseMetadata,
    case_dir: Path,
    prompt: str,
    context_files: list[str],
    model: str,
    attempt: int,
    feedback_rounds: int,
    context_pack: str | None = None,
) -> EvalResult:
    """Evaluate one case/attempt — extracted so the caller can wrap it
    in a broad try/except without duplicating the happy-path logic."""
    llm_response = call_model(
        model=model,
        prompt=prompt,
        context_files=context_files,
        context_pack=context_pack,
    )

    result = evaluate(
        case_dir=case_dir,
        generated_code=llm_response.generated_code,
        model=model,
        attempt=attempt,
        token_usage=llm_response.token_usage,
        cost_usd=llm_response.cost_usd,
        category=meta.category,
    )
    result.sdk = meta.sdk
    result.tier = meta.tier
    result.reasoning_types = meta.reasoning_types
    result.raw_response = llm_response.raw_text or None

    # Compiler feedback loop: retry with error context on early failures
    if (
        feedback_rounds > 0
        and not result.passed
        and result.failed_at_layer is not None
        and result.failed_at_layer <= 1
    ):
        for feedback_round in range(feedback_rounds):
            failed_layer = result.layers[result.failed_at_layer]
            error_msg = failed_layer.error or ""
            failed_details = "\n".join(
                f"- {d.check_name}: expected={d.expected}, actual={d.actual}"
                for d in failed_layer.details
                if not d.passed
            )
            error_info = (
                "\n".join(filter(None, [error_msg, failed_details])) or "Check failed"
            )
            feedback_prompt = (
                f"Your previous code had the following error:\n"
                f"```\n{error_info[:800]}\n```\n\n"
                f"Original task:\n{prompt}\n\n"
                f"Please fix it and output ONLY the complete corrected file."
            )
            fb_response = call_model(
                model=model,
                prompt=feedback_prompt,
                context_pack=context_pack,
            )
            generated_code = fb_response.generated_code
            result = evaluate(
                case_dir=case_dir,
                generated_code=generated_code,
                model=model,
                attempt=attempt,
                token_usage=fb_response.token_usage,
                cost_usd=fb_response.cost_usd,
                category=meta.category,
            )
            result.sdk = meta.sdk
            result.tier = meta.tier
            result.reasoning_types = meta.reasoning_types
            result.raw_response = fb_response.raw_text or None
            logger.info(
                "Feedback round %d/%d for case %s: %s",
                feedback_round + 1,
                feedback_rounds,
                meta.id,
                "PASS" if result.passed else f"FAIL@L{result.failed_at_layer}",
            )
            if result.passed:
                break

    return result


def run_benchmark(
    cases_dir: Path,
    model: str,
    filters: Filters | None = None,
    attempts: int = 1,
    feedback_rounds: int = 0,
    include_private: bool = False,
    extra_cases_dirs: list[Path] | None = None,
    checkpoint_path: Path | None = None,
    context_pack: str | None = None,
) -> list[EvalResult]:
    """Run the benchmark pipeline: discover, filter, LLM call, evaluate.

    Args:
        cases_dir: Root directory containing case subdirectories.
        model: Model identifier for LLM calls.
        filters: Optional filtering criteria.
        attempts: Number of attempts per case (for pass@k calculation).
        feedback_rounds: Number of compiler-feedback retry rounds (0 = disabled).
            When > 0 and a case fails at L0 or L1, the error message is fed back
            to the LLM for up to `feedback_rounds` additional attempts.
        include_private: If True, include private (held-out) cases.
            Defaults to False for contamination prevention.
        extra_cases_dirs: Additional directories to discover cases from
            (e.g., private cases from a separate repo).
        checkpoint_path: Optional path to a JSONL checkpoint file.
            If the file exists, previously completed cases are loaded
            and skipped. Each newly completed case is appended
            immediately so the run can resume after an interruption.
        context_pack: Optional run-wide context (team CLAUDE.md or expert
            pack content) prepended to every LLM prompt. See
            docs/CONTEXT-QUALITY-MODE.md.

    Returns:
        List of EvalResult for all case/attempt combinations.

    Raises:
        BenchmarkAbortedError: a build image is missing, or MAX_INVALID_STREAK
            samples in a row produced no graded answer.
    """
    effective_filters = filters or Filters()
    if not include_private and effective_filters.visibility is None:
        effective_filters.visibility = Visibility.PUBLIC
    all_cases = discover_cases(cases_dir)
    for extra_dir in extra_cases_dirs or []:
        all_cases.extend(discover_cases(extra_dir))
    selected = filter_cases(all_cases, effective_filters)

    if not selected:
        logger.warning("No cases selected after filtering")
        return []

    missing = missing_images(case_dir for case_dir, _ in selected)
    if missing:
        raise BenchmarkAbortedError(
            f"Docker image(s) not found: {', '.join(missing)}. Build or pull them "
            "first (see README, Docker images); their cases would all fail L1"
        )

    # Load checkpoint from a prior interrupted run (if any)
    completed: dict[tuple[str, int], EvalResult] = {}
    if checkpoint_path is not None:
        completed = _load_checkpoint(checkpoint_path)

    results: list[EvalResult] = list(completed.values())
    total_tasks = len(selected) * attempts
    skipped = 0
    invalid_streak = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
    ) as progress:
        task = progress.add_task(
            f"Running {len(selected)} cases x {attempts} attempts",
            total=total_tasks,
        )

        for case_dir, meta in selected:
            prompt = _load_prompt(case_dir)
            prompt = _inject_board_target(prompt, meta)
            context_files = _collect_context_files(case_dir)

            for attempt in range(1, attempts + 1):
                # Skip samples already completed in a prior (interrupted) run
                if (meta.id, attempt) in completed:
                    skipped += 1
                    progress.advance(task)
                    continue

                progress.update(
                    task,
                    description=f"[{meta.id}] attempt {attempt}/{attempts}",
                )

                try:
                    result = _run_single_case(
                        meta=meta,
                        case_dir=case_dir,
                        prompt=prompt,
                        context_files=context_files,
                        model=model,
                        attempt=attempt,
                        feedback_rounds=feedback_rounds,
                        context_pack=context_pack,
                    )
                except Exception as exc:  # noqa: BLE001
                    # Catch ANY per-case error (UnicodeDecodeError,
                    # network timeouts, JSON parse failures, etc.) so
                    # one broken case doesn't kill the entire run.
                    logger.exception(
                        "Case %s attempt %d: %s — no graded answer",
                        meta.id,
                        attempt,
                        type(exc).__name__,
                    )
                    result = _make_error_result(meta, model, attempt, exc)

                results.append(result)
                progress.advance(task)

                # Checkpoint: persist immediately so crashes don't
                # discard hours of prior progress.
                if checkpoint_path is not None:
                    _append_checkpoint(checkpoint_path, result)

                if result.invalid_reason is not None:
                    status = "INVALID"
                    invalid_streak += 1
                else:
                    status = (
                        "PASS" if result.passed else f"FAIL@L{result.failed_at_layer}"
                    )
                    invalid_streak = 0
                logger.info(
                    "Case %s attempt %d: %s",
                    meta.id,
                    attempt,
                    status,
                )
                if invalid_streak >= MAX_INVALID_STREAK:
                    raise BenchmarkAbortedError(
                        f"{invalid_streak} samples in a row produced no graded "
                        f"answer; last: {result.invalid_reason}"
                    )

    if skipped:
        logger.info(
            "Resumed from checkpoint: %d samples skipped, %d new",
            skipped,
            len(results) - len(completed),
        )
    logger.info("Benchmark complete: %d results", len(results))
    return results
