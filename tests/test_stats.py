"""Intervals over clustered samples and paired model comparison."""

import pytest

from embedeval.stats import (
    clustered_ci,
    effective_samples,
    paired_difference,
    wilson_ci,
)


def _width(ci: tuple[float, float]) -> float:
    return ci[1] - ci[0]


class TestWilson:
    def test_zero_trials(self) -> None:
        assert wilson_ci(0.0, 0) == (0.0, 0.0)

    def test_all_pass_narrows_with_n(self) -> None:
        lo_small, hi_small = wilson_ci(1.0, 5)
        lo_big, hi_big = wilson_ci(1.0, 500)
        assert hi_small == 1.0 and lo_small < 0.6
        assert lo_big > lo_small and hi_big >= 0.999

    def test_half_pass_centered(self) -> None:
        lo, hi = wilson_ci(0.5, 100)
        assert 0.39 < lo < 0.42
        assert 0.58 < hi < 0.61

    def test_bounds_stay_in_unit_interval(self) -> None:
        lo, hi = wilson_ci(0.0, 10)
        assert lo == 0.0 and 0.0 < hi < 1.0


class TestClusteredCi:
    def test_repeating_deterministic_cases_adds_nothing(self) -> None:
        # 100 cases, each always or never passing: three runs know what one did.
        rates = [1.0] * 80 + [0.0] * 20
        once, thrice = clustered_ci(rates, 100), clustered_ci(rates, 300)
        assert _width(thrice) == pytest.approx(_width(once), rel=0.02)
        assert _width(thrice) > 1.5 * _width(wilson_ci(0.8, 300))

    def test_varying_cases_gain_from_repeats(self) -> None:
        # Every case is a coin flip, so repeats are as good as new cases.
        rates = [1 / 3, 2 / 3] * 50
        assert effective_samples(rates, 300) == 300

    def test_never_outside_cases_and_samples(self) -> None:
        for rates in ([1.0] * 10, [0.0, 1.0] * 5, [1 / 3] * 10):
            assert 10 <= effective_samples(rates, 30) <= 30

    def test_empty_and_single_case(self) -> None:
        assert clustered_ci([], 0) == (0.0, 0.0)
        assert effective_samples([1.0], 3) == 1.0


class TestPairedDifference:
    def test_consistent_gain_is_significant(self) -> None:
        base = {f"c{i}": float(i >= 12) for i in range(100)}
        new = dict.fromkeys(base, 1.0)
        d = paired_difference(new, base)
        assert d.difference == pytest.approx(0.12)
        assert d.significant and d.ci95[0] > 0

    def test_swaps_that_cancel_are_noise(self) -> None:
        base = {f"c{i}": 1.0 for i in range(50)}
        new = dict(base)
        base["c0"] = base["c1"] = 0.0
        new["c2"] = new["c3"] = new["c4"] = 0.0
        d = paired_difference(new, base)
        assert not d.significant
        assert d.ci95[0] < 0 < d.ci95[1]

    def test_identical_models(self) -> None:
        rates = {"a": 1.0, "b": 0.0}
        d = paired_difference(rates, rates)
        assert (d.difference, d.p_value, d.detectable) == (0.0, 1.0, 0.0)

    def test_only_common_cases_count(self) -> None:
        d = paired_difference({"a": 1, "b": 1, "x": 0}, {"a": 1, "b": 1, "y": 0})
        assert d.n_cases == 2 and d.difference == 0.0

    def test_too_few_common_cases(self) -> None:
        with pytest.raises(ValueError, match="at least 2"):
            paired_difference({"a": 1.0}, {"a": 1.0, "b": 0.0})
