# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored-10 | 96.2% | 276 | 287 |
| n2-rescored-10 | 94.8% | 272 | 287 |
| n3-rescored-10 | 95.1% | 273 | 287 |

## Aggregate

- Mean pass@1: **95.4%**
- Sample stdev: 0.73%
- 95% CI (Wilson, pooled n×cases=861): [93.7%, 96.6%]
- Case stability: 92.7% (266/287 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 4 |
| 1 | 7 |
| 2 | 14 |
| 3 | 262 |
