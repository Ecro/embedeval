# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored-5c | 97.4% | 260 | 267 |
| n2-rescored-5c | 96.6% | 258 | 267 |
| n3-rescored-5c | 96.6% | 258 | 267 |

## Aggregate

- Mean pass@1: **96.9%**
- Sample stdev: 0.43%
- 95% CI (Wilson, pooled n×cases=801): [95.4%, 97.9%]
- Case stability: 95.1% (254/267 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 3 |
| 1 | 3 |
| 2 | 10 |
| 3 | 251 |
