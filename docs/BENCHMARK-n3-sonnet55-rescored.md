# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored | 78.7% | 210 | 267 |
| n2-rescored | 77.5% | 207 | 267 |
| n3-rescored | 79.4% | 212 | 267 |

## Aggregate

- Mean pass@1: **78.5%**
- Sample stdev: 0.94%
- 95% CI (Wilson, pooled n×cases=801): [75.6%, 81.2%]
- Case stability: 84.6% (226/267 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 37 |
| 1 | 20 |
| 2 | 21 |
| 3 | 189 |
