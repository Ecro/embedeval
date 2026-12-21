# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| iso-n1 | 98.4% | 304 | 309 |
| iso-n2 | 98.4% | 304 | 309 |
| iso-n3 | 97.4% | 301 | 309 |

## Aggregate

- Mean pass@1: **98.1%**
- Sample stdev: 0.56%
- 95% CI (Wilson, clustered by case: 927 samples ≈ 380 independent): [96.1%, 99.0%] (recomputed 2026-12-22 from the distribution below; first published as [97.0%, 98.8%], which counted three runs of a case as independent)
- Case stability: 98.4% (304/309 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 4 |
| 1 | 1 |
| 2 | 4 |
| 3 | 300 |
