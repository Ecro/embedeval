# n=3 aggregate — claude-code://claude-sonnet-5-5

## Per-run pass@1

| Run | pass@1 | passed | total |
|-----|--------|--------|-------|
| n1-rescored-3b | 80.9% | 216 | 267 |
| n2-rescored-3b | 78.3% | 209 | 267 |
| n3-rescored-3b | 79.0% | 211 | 267 |

## Aggregate

- Mean pass@1: **79.4%**
- Sample stdev: 1.35%
- 95% CI (Wilson, pooled n×cases=801): [76.5%, 82.1%]
- Case stability: 86.1% (230/267 stable across all runs)

## Pass-count distribution

| Passed in k of 3 runs | Cases |
|------------------------|-------|
| 0 | 37 |
| 1 | 17 |
| 2 | 20 |
| 3 | 193 |
