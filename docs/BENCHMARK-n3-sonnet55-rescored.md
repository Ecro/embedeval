# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored-7 | 95.9% | 256 | 267 |
| n2-rescored-7 | 94.0% | 251 | 267 |
| n3-rescored-7 | 94.8% | 253 | 267 |

## Aggregate

- Mean pass@1: **94.9%**
- Sample stdev: 0.94%
- 95% CI (Wilson, pooled n×cases=801): [93.1%, 96.2%]
- Case stability: 92.1% (246/267 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 4 |
| 1 | 8 |
| 2 | 13 |
| 3 | 242 |
