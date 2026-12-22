# EmbedEval Leaderboard

<!-- SCHEMA_VERSION: 1 -->


## Model Comparison

| Model | pass@1 (full) | pass@1 (quality) | 95% CI | pass@5 | Passed | Quality | Total | Samples |
|-------|---------------|------------------|--------|--------|--------|---------|-------|---------|
| claude-code://claude-haiku-5-5 | 87.1% | 98.4% | [82.9%, 90.3%] | — | 269 | 304 | 309 | n=1 |
| claude-code://claude-sonnet-5-5 | 97.4% | 99.7% | [95.0%, 98.7%] | — | 301 | 308 | 309 | n=1 |

*pass@1 (full) = all layers must pass. pass@1 (quality) = L0+L3 only (code quality, ignoring build/runtime).*

## Not Comparable (older results)

Do not rank these against the table above.

| Model | pass@1 (full) | Total | Why |
|-------|---------------|-------|-----|
| claude-code://claude-opus-5 | 70.0% | 267 | 267 case(s) answered before 2026-12-11 with the repository in view |
| claude-code://claude-sonnet-5 | 67.3% | 263 | 263 case(s) answered before 2026-12-11 with the repository in view |
| claude-code://haiku | 57.1% | 233 | 233 case(s) answered before 2026-12-11 with the repository in view |
| claude-code://sonnet | 67.4% | 233 | 239 case(s) answered before 2026-12-11 with the repository in view |

## Verification Level Breakdown

pass@1 by how much of the grading actually executed. Static-only and
l1_skip cases auto-pass L1/L2 and are graded by regex checks alone;
compare models on the executed slice before reading the headline.
Tracker-only results are classified by each case's current level.

| Model | Executed (D+E+F) | Static (A+B) | A. Static only | B. l1_skip | C. Compile only | D. Run | E. Run + output | F. Run + hidden tests |
|-------|------------------|--------------|----------------|------------|-----------------|--------|-----------------|-----------------------|
| claude-code://claude-haiku-5-5 | 89.1% (114/128) | 100.0% (30/30) | 100.0% (25/25) | 100.0% (5/5) | 82.8% (125/151) | 94.1% (32/34) | 66.7% (4/6) | 88.6% (78/88) |
| claude-code://claude-sonnet-5-5 | 97.7% (125/128) | 100.0% (30/30) | 100.0% (25/25) | 100.0% (5/5) | 96.7% (146/151) | 100.0% (34/34) | 100.0% (6/6) | 96.6% (85/88) |

## Task Format Breakdown

pass@1 by what the case asks for: write a file from a listed
requirement set, meet unstated safeguards from stated operating
conditions, repair a file from a bug report, or add a module to a
project whose other files and conventions are given.

| Model | Generate (requirements listed) | Implicit (conditions only) | Fix (bug report) | Extend (existing project) |
|-------|--------------------------------|----------------------------|------------------|---------------------------|
| claude-code://claude-haiku-5-5 | 86.1% (247/287) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (6/6) |
| claude-code://claude-sonnet-5-5 | 97.2% (279/287) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (6/6) |

## Tier Breakdown

| Model | Tier | pass@1 | Passed | Total |
|-------|------|--------|--------|-------|
| claude-code://claude-haiku-5-5 | Sanity (not scored) | 100.0% | 4 | 4 |
| claude-code://claude-haiku-5-5 | Core | 89.0% | 129 | 145 |
| claude-code://claude-haiku-5-5 | Challenge | 85.0% | 136 | 160 |
| claude-code://claude-sonnet-5-5 | Sanity (not scored) | 100.0% | 4 | 4 |
| claude-code://claude-sonnet-5-5 | Core | 97.2% | 141 | 145 |
| claude-code://claude-sonnet-5-5 | Challenge | 97.5% | 156 | 160 |

## Reasoning Type Breakdown

| Model | Reasoning Type | pass@1 | Cases | LLM Reliability |
|-------|----------------|--------|-------|-----------------|
| claude-code://claude-haiku-5-5 | L1 API Recall | 86.7% | 248 | Review recommended |
| claude-code://claude-haiku-5-5 | L2 Rule Application | 89.2% | 203 | Review recommended |
| claude-code://claude-haiku-5-5 | L3 Cross-Domain | 87.0% | 77 | Review recommended |
| claude-code://claude-haiku-5-5 | L4 System Reasoning | 88.6% | 175 | Review recommended |
| claude-code://claude-sonnet-5-5 | L1 API Recall | 97.2% | 248 | Reliable |
| claude-code://claude-sonnet-5-5 | L2 Rule Application | 98.0% | 203 | Reliable |
| claude-code://claude-sonnet-5-5 | L3 Cross-Domain | 97.4% | 77 | Reliable |
| claude-code://claude-sonnet-5-5 | L4 System Reasoning | 97.7% | 175 | Reliable |

## SDK Breakdown

| Model | SDK | pass@1 | Passed | Total | Notes |
|-------|-----|--------|--------|-------|-------|
| claude-code://claude-haiku-5-5 | zephyr | 84.2% | 197 | 234 |  |
| claude-code://claude-haiku-5-5 | embedded-linux | 98.2% | 54 | 55 |  |
| claude-code://claude-haiku-5-5 | freertos | 100.0% | 2 | 2 | thin bucket (n<8) |
| claude-code://claude-haiku-5-5 | esp-idf | 90.0% | 9 | 10 |  |
| claude-code://claude-haiku-5-5 | stm32-hal | 87.5% | 7 | 8 |  |
| claude-code://claude-sonnet-5-5 | zephyr | 96.6% | 226 | 234 |  |
| claude-code://claude-sonnet-5-5 | embedded-linux | 100.0% | 55 | 55 |  |
| claude-code://claude-sonnet-5-5 | freertos | 100.0% | 2 | 2 | thin bucket (n<8) |
| claude-code://claude-sonnet-5-5 | esp-idf | 100.0% | 10 | 10 |  |
| claude-code://claude-sonnet-5-5 | stm32-hal | 100.0% | 8 | 8 |  |

## Category Results

| Category | pass@1 | Passed | Total | Status |
|----------|--------|--------|-------|--------|
| adc | 100.0% | 2 | 2 | PASS |
| ble | 81.8% | 9 | 11 | PASS |
| boot | 69.2% | 9 | 13 | PARTIAL |
| can-bus | 25.0% | 1 | 4 | FAIL |
| control-dsp | 100.0% | 7 | 7 | PASS |
| device-tree | 60.0% | 6 | 10 | PARTIAL |
| dma | 50.0% | 7 | 14 | PARTIAL |
| fault-diagnosis | 100.0% | 4 | 4 | PASS |
| gpio-basic | 100.0% | 6 | 6 | PASS |
| isr-concurrency | 100.0% | 15 | 15 | PASS |
| kconfig | 50.0% | 5 | 10 | PARTIAL |
| linux-driver | 94.4% | 17 | 18 | PASS |
| linux-userspace | 100.0% | 8 | 8 | PASS |
| memory-opt | 76.9% | 10 | 13 | PARTIAL |
| modbus | 50.0% | 2 | 4 | PARTIAL |
| networking | 100.0% | 19 | 19 | PASS |
| ota | 94.4% | 17 | 18 | PASS |
| power-mgmt | 61.5% | 8 | 13 | PARTIAL |
| pwm | 100.0% | 1 | 1 | PASS |
| register-driver | 100.0% | 5 | 5 | PASS |
| security | 100.0% | 10 | 10 | PASS |
| sensor-driver | 100.0% | 14 | 14 | PASS |
| spi-i2c | 100.0% | 14 | 14 | PASS |
| storage | 85.7% | 12 | 14 | PASS |
| threading | 93.8% | 15 | 16 | PASS |
| timer | 100.0% | 15 | 15 | PASS |
| uart | 100.0% | 5 | 5 | PASS |
| watchdog | 100.0% | 12 | 12 | PASS |
| yocto | 100.0% | 14 | 14 | PASS |
| adc | 100.0% | 2 | 2 | PASS |
| ble | 100.0% | 11 | 11 | PASS |
| boot | 84.6% | 11 | 13 | PASS |
| can-bus | 75.0% | 3 | 4 | PARTIAL |
| control-dsp | 100.0% | 7 | 7 | PASS |
| device-tree | 90.0% | 9 | 10 | PASS |
| dma | 92.9% | 13 | 14 | PASS |
| fault-diagnosis | 100.0% | 4 | 4 | PASS |
| gpio-basic | 100.0% | 6 | 6 | PASS |
| isr-concurrency | 100.0% | 15 | 15 | PASS |
| kconfig | 90.0% | 9 | 10 | PASS |
| linux-driver | 100.0% | 18 | 18 | PASS |
| linux-userspace | 100.0% | 8 | 8 | PASS |
| memory-opt | 100.0% | 13 | 13 | PASS |
| modbus | 100.0% | 4 | 4 | PASS |
| networking | 100.0% | 19 | 19 | PASS |
| ota | 100.0% | 18 | 18 | PASS |
| power-mgmt | 92.3% | 12 | 13 | PASS |
| pwm | 100.0% | 1 | 1 | PASS |
| register-driver | 100.0% | 5 | 5 | PASS |
| security | 100.0% | 10 | 10 | PASS |
| sensor-driver | 100.0% | 14 | 14 | PASS |
| spi-i2c | 100.0% | 14 | 14 | PASS |
| storage | 92.9% | 13 | 14 | PASS |
| threading | 100.0% | 16 | 16 | PASS |
| timer | 100.0% | 15 | 15 | PASS |
| uart | 100.0% | 5 | 5 | PASS |
| watchdog | 100.0% | 12 | 12 | PASS |
| yocto | 100.0% | 14 | 14 | PASS |

## Layer Pass Rate Heatmap

| Model| L0 Static| L1 Build| L2 Runtime| L3 Heuristic| L4 Mutation| |
|-------|----------|----------|----------|----------|----------||
| claude-code://claude-haiku-5-5| 99%| 90%| 99%| 99%| 100%| |
| claude-code://claude-sonnet-5-5| 100%| 98%| 100%| 100%| 100%| |

## Failure Distribution

| Layer | Failures | % of Total |
|-------|----------|-----------|
| L0 Static | 0.0 | 8% |
| L1 Build | 0.1 | 80% |
| L2 Runtime | 0.0 | 7% |
| L3 Heuristic | 0.0 | 5% |
| L4 Mutation | 0.0 | 0% |

## Category Breakdown

| Model | Category | Pass@1 | Cases |
|-------|----------|--------|-------|
| claude-code://claude-haiku-5-5 | adc | 100% | 2 |
| claude-code://claude-haiku-5-5 | ble | 82% | 11 |
| claude-code://claude-haiku-5-5 | boot | 69% | 13 |
| claude-code://claude-haiku-5-5 | can-bus | 25% | 4 |
| claude-code://claude-haiku-5-5 | control-dsp | 100% | 7 |
| claude-code://claude-haiku-5-5 | device-tree | 60% | 10 |
| claude-code://claude-haiku-5-5 | dma | 50% | 14 |
| claude-code://claude-haiku-5-5 | fault-diagnosis | 100% | 4 |
| claude-code://claude-haiku-5-5 | gpio-basic | 100% | 6 |
| claude-code://claude-haiku-5-5 | isr-concurrency | 100% | 15 |
| claude-code://claude-haiku-5-5 | kconfig | 50% | 10 |
| claude-code://claude-haiku-5-5 | linux-driver | 94% | 18 |
| claude-code://claude-haiku-5-5 | linux-userspace | 100% | 8 |
| claude-code://claude-haiku-5-5 | memory-opt | 77% | 13 |
| claude-code://claude-haiku-5-5 | modbus | 50% | 4 |
| claude-code://claude-haiku-5-5 | networking | 100% | 19 |
| claude-code://claude-haiku-5-5 | ota | 94% | 18 |
| claude-code://claude-haiku-5-5 | power-mgmt | 62% | 13 |
| claude-code://claude-haiku-5-5 | pwm | 100% | 1 |
| claude-code://claude-haiku-5-5 | register-driver | 100% | 5 |
| claude-code://claude-haiku-5-5 | security | 100% | 10 |
| claude-code://claude-haiku-5-5 | sensor-driver | 100% | 14 |
| claude-code://claude-haiku-5-5 | spi-i2c | 100% | 14 |
| claude-code://claude-haiku-5-5 | storage | 86% | 14 |
| claude-code://claude-haiku-5-5 | threading | 94% | 16 |
| claude-code://claude-haiku-5-5 | timer | 100% | 15 |
| claude-code://claude-haiku-5-5 | uart | 100% | 5 |
| claude-code://claude-haiku-5-5 | watchdog | 100% | 12 |
| claude-code://claude-haiku-5-5 | yocto | 100% | 14 |
| claude-code://claude-sonnet-5-5 | adc | 100% | 2 |
| claude-code://claude-sonnet-5-5 | ble | 100% | 11 |
| claude-code://claude-sonnet-5-5 | boot | 85% | 13 |
| claude-code://claude-sonnet-5-5 | can-bus | 75% | 4 |
| claude-code://claude-sonnet-5-5 | control-dsp | 100% | 7 |
| claude-code://claude-sonnet-5-5 | device-tree | 90% | 10 |
| claude-code://claude-sonnet-5-5 | dma | 93% | 14 |
| claude-code://claude-sonnet-5-5 | fault-diagnosis | 100% | 4 |
| claude-code://claude-sonnet-5-5 | gpio-basic | 100% | 6 |
| claude-code://claude-sonnet-5-5 | isr-concurrency | 100% | 15 |
| claude-code://claude-sonnet-5-5 | kconfig | 90% | 10 |
| claude-code://claude-sonnet-5-5 | linux-driver | 100% | 18 |
| claude-code://claude-sonnet-5-5 | linux-userspace | 100% | 8 |
| claude-code://claude-sonnet-5-5 | memory-opt | 100% | 13 |
| claude-code://claude-sonnet-5-5 | modbus | 100% | 4 |
| claude-code://claude-sonnet-5-5 | networking | 100% | 19 |
| claude-code://claude-sonnet-5-5 | ota | 100% | 18 |
| claude-code://claude-sonnet-5-5 | power-mgmt | 92% | 13 |
| claude-code://claude-sonnet-5-5 | pwm | 100% | 1 |
| claude-code://claude-sonnet-5-5 | register-driver | 100% | 5 |
| claude-code://claude-sonnet-5-5 | security | 100% | 10 |
| claude-code://claude-sonnet-5-5 | sensor-driver | 100% | 14 |
| claude-code://claude-sonnet-5-5 | spi-i2c | 100% | 14 |
| claude-code://claude-sonnet-5-5 | storage | 93% | 14 |
| claude-code://claude-sonnet-5-5 | threading | 100% | 16 |
| claude-code://claude-sonnet-5-5 | timer | 100% | 15 |
| claude-code://claude-sonnet-5-5 | uart | 100% | 5 |
| claude-code://claude-sonnet-5-5 | watchdog | 100% | 12 |
| claude-code://claude-sonnet-5-5 | yocto | 100% | 14 |

## Cross-Benchmark Comparison

| Model | HumanEval | SWE-bench | EmbedEval (full) | EmbedEval (quality) | Embed Gap |
|-------|-----------|-----------|------------------|---------------------|-----------|
| claude-code://claude-haiku-5-5 | 84.0% | 48.2% | 87.1% | 98.4% | +3.1%p |
| claude-code://claude-sonnet-5-5 | 93.7% | 72.2% | 97.4% | 99.7% | +3.7%p |

*Embed Gap = EmbedEval pass@1 - HumanEval. Negative = harder than general coding.*
