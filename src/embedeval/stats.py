"""Uncertainty of pass rates: intervals and paired model comparison.

A benchmark score is an estimate over a sample of *cases*. Three runs over
309 cases are 309 clusters of three correlated outcomes, not 927 independent
trials: a case a model always fails adds one piece of evidence, not three.
Treating them as independent made the published n=3 intervals too narrow
(Miller 2024, "Adding Error Bars to Evals", sections 2.2 and 3.1). Models
answer the same cases, so two of them are compared case by case (section
4.2), which removes the variance due to case difficulty.
"""

from __future__ import annotations

import random
from math import sqrt
from statistics import mean, stdev
from typing import NamedTuple

Z95 = 1.96
# z for a two-sided 5% test plus z for 80% power.
_Z_MDE = 1.96 + 0.8416


def wilson_ci(pass_rate: float, n: float, z: float = Z95) -> tuple[float, float]:
    """Wilson score 95% confidence interval for a pass rate.

    Args:
        pass_rate: Observed pass rate (0.0 to 1.0).
        n: Number of independent trials; may be an effective, fractional one.
        z: Z-score for confidence level (1.96 = 95%).

    Returns:
        (lower, upper) bounds of the confidence interval.
    """
    if n <= 0:
        return (0.0, 0.0)
    denom = 1 + z**2 / n
    center = (pass_rate + z**2 / (2 * n)) / denom
    spread = z * sqrt(pass_rate * (1 - pass_rate) / n + z**2 / (4 * n**2)) / denom
    return (max(0.0, center - spread), min(1.0, center + spread))


def effective_samples(case_rates: list[float], total_samples: int) -> float:
    """Independent trials that ``total_samples`` clustered outcomes are worth.

    ``case_rates`` holds one pass rate per case. The variance of their mean is
    set against that of a binomial proportion; the result lies between the
    number of cases (every case always or never passes) and the number of
    samples (repeats of a case are as varied as different cases).
    """
    n = len(case_rates)
    if n < 2:
        return float(n)
    p = mean(case_rates)
    variance_of_mean = stdev(case_rates) ** 2 / n
    if variance_of_mean == 0:
        return float(n)
    return min(max(p * (1 - p) / variance_of_mean, n), max(total_samples, n))


def clustered_ci(case_rates: list[float], total_samples: int) -> tuple[float, float]:
    """95% interval for the mean pass rate, with cases as the sampling unit."""
    if not case_rates:
        return (0.0, 0.0)
    return wilson_ci(mean(case_rates), effective_samples(case_rates, total_samples))


class PairedDifference(NamedTuple):
    """Pass-rate difference of two models over the cases both answered."""

    n_cases: int
    difference: float  # mean of (new - base) per-case pass rates
    ci95: tuple[float, float]
    p_value: float  # two-sided sign-flip permutation test
    detectable: float  # smallest true difference found with 80% power

    @property
    def significant(self) -> bool:
        return self.p_value < 0.05


def paired_difference(
    new: dict[str, float],
    base: dict[str, float],
    permutations: int = 10_000,
    seed: int = 0,
) -> PairedDifference:
    """Compare two models by their per-case pass rates.

    The permutation test asks how often randomly swapping the two models'
    results within each case gives a difference at least this large. It needs
    no normality, which matters when most cases are tied at 100%.

    Raises:
        ValueError: fewer than two common cases.
    """
    common = sorted(new.keys() & base.keys())
    if len(common) < 2:
        raise ValueError(f"need at least 2 common cases, have {len(common)}")
    diffs = [new[c] - base[c] for c in common]
    n = len(diffs)
    observed = mean(diffs)
    se = stdev(diffs) / sqrt(n)

    moved = [d for d in diffs if d != 0]
    target = abs(sum(moved)) - 1e-9
    rng = random.Random(seed)
    extreme = sum(
        abs(sum(d if rng.random() < 0.5 else -d for d in moved)) >= target
        for _ in range(permutations)
    )
    return PairedDifference(
        n_cases=n,
        difference=observed,
        ci95=(observed - Z95 * se, observed + Z95 * se),
        p_value=(extreme + 1) / (permutations + 1),
        detectable=_Z_MDE * se,
    )
