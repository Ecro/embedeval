# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored-9 | 95.9% | 256 | 267 |
| n2-rescored-9 | 94.8% | 253 | 267 |
| n3-rescored-9 | 94.8% | 253 | 267 |

## Aggregate

- Mean pass@1: **95.1%**
- Sample stdev: 0.65%
- 95% CI (Wilson, pooled n×cases=801): [93.4%, 96.4%]
- Case stability: 92.5% (247/267 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 4 |
| 1 | 7 |
| 2 | 13 |
| 3 | 243 |
