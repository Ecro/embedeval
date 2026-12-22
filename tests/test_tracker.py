"""Tests for test_tracker — especially the case_dir_map path resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from embedeval.models import EvalResult, LayerResult, TokenUsage
from embedeval.test_tracker import (
    ISOLATION_DATE,
    CaseResult,
    TrackerData,
    _case_content_hash,
    contamination_note,
    update_tracker,
)

EMPTY_CONTENT_HASH_PREFIX = "01ba4719"


def _make_result(case_id: str, passed: bool = True) -> EvalResult:
    return EvalResult(
        case_id=case_id,
        model="test-model",
        attempt=1,
        generated_code="int main(void) { return 0; }",
        layers=[
            LayerResult(
                layer=0,
                name="static_analysis",
                passed=passed,
                details=[],
                duration_seconds=0.0,
            )
        ],
        failed_at_layer=None if passed else 0,
        passed=passed,
        total_score=1.0 if passed else 0.0,
        duration_seconds=0.1,
        token_usage=TokenUsage(input_tokens=10, output_tokens=20, total_tokens=30),
        cost_usd=0.0,
    )


def _make_case_dir(root: Path, case_id: str, content: str) -> Path:
    case_dir = root / case_id
    case_dir.mkdir(parents=True)
    (case_dir / "prompt.md").write_text(content)
    (case_dir / "case.yaml").write_text(f"id: {case_id}\n")
    return case_dir


def test_update_tracker_records_correct_hash_for_public_case(tmp_path: Path):
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    _make_case_dir(cases_dir, "pub-001", "public content")

    tracker = TrackerData()
    tracker = update_tracker(
        tracker, [_make_result("pub-001")], cases_dir, "test-model"
    )

    stored = tracker.results["test-model"]["pub-001"].case_git_hash
    assert stored != "unknown"
    assert not stored.startswith(EMPTY_CONTENT_HASH_PREFIX)


def test_update_tracker_records_unknown_without_map_for_private_case(
    tmp_path: Path,
):
    """Regression: without case_dir_map, private cases should NOT silently
    get the empty-content hash — they should be clearly marked 'unknown'."""
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    priv_dir = tmp_path / "private_cases"
    priv_dir.mkdir()
    _make_case_dir(priv_dir, "priv-001", "private content")

    tracker = TrackerData()
    tracker = update_tracker(
        tracker, [_make_result("priv-001")], cases_dir, "test-model"
    )

    stored = tracker.results["test-model"]["priv-001"].case_git_hash
    # Must not be the silent empty-content hash that caused the original bug
    assert not stored.startswith(EMPTY_CONTENT_HASH_PREFIX), (
        "Private case without map should not record empty-content hash — "
        "got the exact stale value that caused --retest-only churn"
    )
    assert stored == "unknown"


def test_update_tracker_uses_case_dir_map_for_private_case(tmp_path: Path):
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    priv_dir = tmp_path / "private_cases"
    priv_dir.mkdir()
    real_priv_dir = _make_case_dir(priv_dir, "priv-001", "private content")

    case_dir_map = {"priv-001": real_priv_dir}

    tracker = TrackerData()
    tracker = update_tracker(
        tracker,
        [_make_result("priv-001")],
        cases_dir,
        "test-model",
        case_dir_map=case_dir_map,
    )

    stored = tracker.results["test-model"]["priv-001"].case_git_hash
    assert stored != "unknown"
    assert not stored.startswith(EMPTY_CONTENT_HASH_PREFIX)
    # And matches what a direct hash of the real dir would produce
    assert stored == _case_content_hash(real_priv_dir)


def test_update_tracker_map_overrides_cases_dir_for_same_id(tmp_path: Path):
    """When a case_id exists in both cases_dir and the map, map wins."""
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    _make_case_dir(cases_dir, "shared-001", "content A")

    alt_root = tmp_path / "alt"
    alt_root.mkdir()
    alt_dir = _make_case_dir(alt_root, "shared-001", "content B — different")

    tracker = TrackerData()
    tracker = update_tracker(
        tracker,
        [_make_result("shared-001")],
        cases_dir,
        "test-model",
        case_dir_map={"shared-001": alt_dir},
    )
    stored = tracker.results["test-model"]["shared-001"].case_git_hash
    assert stored == _case_content_hash(alt_dir)
    assert stored != _case_content_hash(cases_dir / "shared-001")


def test_case_content_hash_is_path_representation_independent(tmp_path: Path):
    """Regression: hash must be identical for the same directory regardless
    of whether it was reached via a relative or absolute path. The earlier
    version invoked `git ls-tree` with cwd=parent.parent, which silently
    returned empty for relative paths outside that cwd's repo — producing
    different hashes and causing --retest-only to re-flag every private
    case on every run."""
    import os

    case_dir = _make_case_dir(tmp_path / "cases", "case-001", "content")

    abs_hash = _case_content_hash(case_dir.resolve())

    old_cwd = Path.cwd()
    try:
        os.chdir(tmp_path)
        rel_hash = _case_content_hash(Path("cases/case-001"))
    finally:
        os.chdir(old_cwd)

    assert abs_hash == rel_hash
    assert abs_hash != "unknown"


def test_case_content_hash_changes_when_file_content_changes(tmp_path: Path):
    case_dir = _make_case_dir(tmp_path / "cases", "case-001", "version 1")
    h1 = _case_content_hash(case_dir)

    (case_dir / "prompt.md").write_text("version 2 — different")
    h2 = _case_content_hash(case_dir)

    assert h1 != h2


def test_case_content_hash_ignores_pycache(tmp_path: Path):
    """__pycache__ and dotfiles shouldn't affect the semantic hash."""
    case_dir = _make_case_dir(tmp_path / "cases", "case-001", "content")
    h_before = _case_content_hash(case_dir)

    pycache = case_dir / "__pycache__"
    pycache.mkdir()
    (pycache / "checks.cpython-312.pyc").write_bytes(b"\x00\x01\x02")
    (case_dir / ".DS_Store").write_bytes(b"junk")

    h_after = _case_content_hash(case_dir)
    assert h_before == h_after


def test_update_tracker_counts_attempts_per_case(tmp_path: Path):
    """Multiple EvalResults for the same case_id should collapse into a
    single CaseResult whose `attempts` equals the count. Context-compare
    surfaces this so users aren't misled by last-attempt-only effects."""
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    _make_case_dir(cases_dir, "c-001", "content")
    _make_case_dir(cases_dir, "c-002", "content")

    # Simulate 3 attempts for c-001, 1 attempt for c-002
    results = [
        _make_result("c-001", passed=False),
        _make_result("c-001", passed=False),
        _make_result("c-001", passed=True),
        _make_result("c-002", passed=True),
    ]

    tracker = TrackerData()
    tracker = update_tracker(tracker, results, cases_dir, "test-model")

    cr1 = tracker.results["test-model"]["c-001"]
    cr2 = tracker.results["test-model"]["c-002"]
    assert cr1.attempts == 3
    assert cr2.attempts == 1
    # Last attempt's pass status wins (pre-existing behavior)
    assert cr1.passed is True


def test_update_tracker_sums_tokens_and_cost_across_attempts(tmp_path: Path):
    """Token and cost aggregates must SUM across all attempts in the
    batch. The benchmark pays for every attempt, not just the last one,
    so context-compare's "Total tokens used" footer reports the true
    spend — not the final attempt's tokens only."""
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    _make_case_dir(cases_dir, "c-001", "content")

    # Helper to overwrite token usage / cost after _make_result
    from embedeval.models import TokenUsage

    def _result_with_tokens(
        case_id: str, in_tok: int, out_tok: int, cost: float
    ):
        r = _make_result(case_id, passed=True)
        r.token_usage = TokenUsage(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=in_tok + out_tok,
        )
        r.cost_usd = cost
        return r

    results = [
        _result_with_tokens("c-001", 100, 50, 0.001),
        _result_with_tokens("c-001", 200, 75, 0.003),
        _result_with_tokens("c-001", 150, 60, 0.002),
    ]

    tracker = TrackerData()
    tracker = update_tracker(tracker, results, cases_dir, "test-model")

    cr = tracker.results["test-model"]["c-001"]
    assert cr.input_tokens == 450  # 100 + 200 + 150
    assert cr.output_tokens == 185  # 50 + 75 + 60
    assert cr.cost_usd == pytest.approx(0.006)  # 0.001 + 0.003 + 0.002
    assert cr.attempts == 3


def test_update_tracker_mixed_public_and_private(tmp_path: Path):
    """Both a public case and a private case in one update call get
    non-empty, distinct hashes."""
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    pub_dir = _make_case_dir(cases_dir, "pub-001", "public")

    priv_root = tmp_path / "private_cases"
    priv_root.mkdir()
    priv_dir = _make_case_dir(priv_root, "priv-001", "private")

    tracker = TrackerData()
    tracker = update_tracker(
        tracker,
        [_make_result("pub-001"), _make_result("priv-001")],
        cases_dir,
        "test-model",
        case_dir_map={"pub-001": pub_dir, "priv-001": priv_dir},
    )

    pub_hash = tracker.results["test-model"]["pub-001"].case_git_hash
    priv_hash = tracker.results["test-model"]["priv-001"].case_git_hash
    assert pub_hash != priv_hash
    for h in (pub_hash, priv_hash):
        assert h != "unknown"
        assert not h.startswith(EMPTY_CONTENT_HASH_PREFIX)


def test_invalid_sample_leaves_the_tracked_verdict_alone(tmp_path: Path):
    cases = tmp_path / "cases"
    for cid in ("case-001", "case-002"):
        _make_case_dir(cases, cid, "p")
    tracker = update_tracker(TrackerData(), [_make_result("case-001")], cases, "m")
    invalid = [
        _make_result(cid, passed=False).model_copy(update={"invalid_reason": "timeout"})
        for cid in ("case-001", "case-002")
    ]
    tracker = update_tracker(tracker, invalid, cases, "m")
    assert tracker.results["m"]["case-001"].passed
    assert "case-002" not in tracker.results["m"]  # still "never tested"


def _tracked(tested_at: str) -> CaseResult:
    return CaseResult(
        case_id="c", model="m", passed=True, case_git_hash="h", tested_at=tested_at
    )


@pytest.mark.parametrize(
    ("model", "tested_at", "noted"),
    [
        ("claude-code://sonnet", "2026-09-09T00:00:00", True),
        ("claude-code://sonnet", "2026-12-12T00:00:00", False),
        # API calls never saw the repository.
        ("gpt-4", "2026-09-09T00:00:00", False),
    ],
)
def test_contamination_note(model: str, tested_at: str, noted: bool):
    tracker = TrackerData(results={model: {"case-001": _tracked(tested_at)}})
    assert (contamination_note(tracker, model) is not None) is noted


def test_one_old_verdict_is_enough_for_a_note():
    results = {"a": _tracked("2026-09-09T00:00:00"), "b": _tracked(ISOLATION_DATE)}
    tracker = TrackerData(results={"claude-code://m": results})
    note = contamination_note(tracker, "claude-code://m")
    assert note is not None and note.startswith("1 case(s)")
    assert contamination_note(TrackerData(), "claude-code://m") is None
