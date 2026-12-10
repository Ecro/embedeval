# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored-11 | 96.4% | 298 | 309 |
| n2-rescored-11 | 95.1% | 294 | 309 |
| n3-rescored-11 | 95.5% | 295 | 309 |

## Aggregate

- Mean pass@1: **95.7%**
- Sample stdev: 0.67%
- 95% CI (Wilson, pooled n×cases=927): [94.2%, 96.8%]
- Case stability: 93.2% (288/309 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 4 |
| 1 | 7 |
| 2 | 14 |
| 3 | 284 |
