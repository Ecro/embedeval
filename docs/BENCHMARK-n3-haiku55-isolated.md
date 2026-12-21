# n=3 aggregate — claude-code://claude-haiku-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| iso-n1 | 86.1% | 266 | 309 |
| iso-n2 | 87.1% | 269 | 309 |
| iso-n3 | 87.1% | 269 | 309 |

## Aggregate

- Mean pass@1: **86.7%**
- Sample stdev: 0.56%
- 95% CI (Wilson, clustered by case: 927 samples ≈ 432 independent): [83.2%, 89.6%] (recomputed 2026-12-22 from the distribution below; first published as [84.4%, 88.8%], which counted three runs of a case as independent)
- Case stability: 85.1% (263/309 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 21 |
| 1 | 14 |
| 2 | 32 |
| 3 | 242 |
