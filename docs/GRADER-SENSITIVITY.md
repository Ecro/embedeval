# Grader sensitivity (false-pass audit, 2026-12)

How often the grader catches a known violation. For every case we seeded one bug per explicit prompt requirement into the reference solution (2,628 in all), then ran each mutated reference through the full grader: L0/L3 checks, Docker build, native_sim/QEMU run and hidden Ztest suites. A case's **sensitivity** is the share of its seeded violations that fail. 62 mutations no longer apply because the reference changed after they were written; they are left out, leaving 2566.

**Read the "after" column with care.** The two hardening rounds targeted exactly these violations, so "after" measures how many of the holes we found were closed, not how well the grader catches bugs it has never seen. Only safety rules were closed, by decision: error handling, concurrency, ordering, security, state machines. Wrong values, prints and other functional omissions were left open. The held-out measurement below gives the unbiased number.

## Overall

| | Violations that pass the grader | Sensitivity |
|---|---|---|
| Before hardening | 1367 / 2566 | 46.7% |
| After two rounds | 809 / 2566 | 68.5% |

Still-passing violations by kind (classified by a reviewer): value 437, other 271, print 97, safety 4. The 4 open safety rows are rules the prompt does not state (return codes of `bt_enable`, `counter_set_channel_alarm`, `wdt_setup`) and one mutation that no longer reproduces its bug.

## Held-out measurement (unseen violations, 2026-12-10)

To get the unbiased number, nine new agents wrote a second violation set without seeing any check, the first set or this document: 3,335 violations, one per explicit prompt requirement, each labelled safety / value / print / other. Their validator only said whether a mutation changed the reference, never whether the grader caught it. Each violation was run through the full grader twice: the current tree (`fae0d7a`, private `29bb124`) and the pre-audit tree (`267b18b`, private `146ce4d`). A separate blind review, which saw only the prompt, the reference and the diff, judged 3,223 (96.6%) real violations of their prompt, 104 not violations and 8 unclear; only the 3,223 are counted. Every reference passed the full grader in both trees.

| | Pre-audit grader | Current grader |
|---|---|---|
| All (3,223 / 3,112 that apply) | 41.4% | **57.8%** (95% CI 56.1–59.5) |
| safety | 42.5% | **78.8%** |
| value | 42.0% | 48.7% |
| other | 50.4% | 58.9% |
| print | 7.4% | 8.6% |

- **The seeded-set "after" figure (68.5%) is about 11 points optimistic.** On bugs it was not tuned against, the grader catches 57.8%.
- **The hardening generalised.** On the 3,215 violations that apply in both trees, the current grader newly catches 525 and misses 1 that the pre-audit grader caught (ota-011, a check relaxed because it failed correct code). Safety rules, the only kind that was hardened, went from 43% to 79%.
- **Value and print holes stay open by decision**, so about half of wrong constants and nearly all wrong log text still pass.
- **By SDK (current):** embedded-linux 64%, zephyr 58%, freertos 55%, stm32-hal 43%, esp-idf 34%. The last three have no build step.
- **By level (current):** executed_tests 70%, static 57%, compile_only 56%, executed_output 51%, l1_skipped 48%, executed 47%.
- **Public 59.7%, private 49.4%.** Per-case median 58%; the weakest cases catch 10–25% (e.g. memory-opt-011, storage-012, adc-002, yocto-003, ble-002, esp-gpio-001).
- **Possible over-strictness.** The current grader rejects 22 of the 104 variants the review judged not violations (the pre-audit grader rejected 13). Judged one by one: 14 were checks rejecting a valid variant and were relaxed or deleted (ble-008, ble-010, dma-008, esp-adc-001, esp-nvs-001, esp-spi-001, kconfig-003/004/005, networking-002, networking-kernel-002, power-mgmt-006, stm32-freertos-002, stm32-spi-001, threading-006, yocto-009); in the other 8 the reviewer was wrong and the check right (dma-005/006/012 semaphore reset, storage-001, threading-003, confirmed by the hidden tests). No stored Sonnet 5.5 answer changed outcome from these.
- **Case defects.** The writers flagged 35 references or prompts as broken; checked one by one, 34 were (1 already fixed, 9 claims rejected) and all are fixed. Eleven prompt changes meant regeneration; the re-score is 95.1% (n=3).
- **Numbers above are from before those fixes.** The set has not been re-measured on the fixed tree.

The held-out set is kept unspent by decision: none of its holes are closed, so it can measure the grader again after later changes. Like the first set, it lives outside the repository because it contains private-case code.

## By verification level (first, seeded set)

| Level | Seeded | Caught before | Caught after |
|---|---|---|---|
| compile_only | 894 | 43% | 67% |
| executed | 247 | 34% | 56% |
| executed_output | 35 | 31% | 57% |
| executed_tests | 470 | 63% | 86% |
| l1_skipped | 99 | 29% | 65% |
| static | 821 | 49% | 65% |

## By SDK (first, seeded set)

| SDK | Seeded | Caught before | Caught after |
|---|---|---|---|
| embedded-linux | 617 | 56% | 71% |
| esp-idf | 95 | 23% | 43% |
| freertos | 16 | 38% | 56% |
| stm32-hal | 93 | 27% | 49% |
| zephyr | 1745 | 46% | 70% |

## Per case

Sorted by sensitivity after hardening, lowest first. "Open" counts the still-passing violations by kind.

| Case | Visibility | Level | Seeded | Caught before | Caught after | Open (value / print / other / safety) |
|---|---|---|---|---|---|---|
| adc-002 | public | executed | 14 | 2 (14%) | 2 (14%) | 10 / 1 / 1 / 0 |
| esp-gpio-001 | public | static | 7 | 1 (14%) | 1 (14%) | 3 / 1 / 2 / 0 |
| memory-opt-011 | public | executed | 7 | 0 (0%) | 1 (14%) | 0 / 1 / 5 / 0 |
| timer-008 | public | executed_output | 6 | 1 (17%) | 1 (17%) | 2 / 0 / 3 / 0 |
| ota-009 | private | compile_only | 5 | 1 (20%) | 1 (20%) | 0 / 4 / 0 / 0 |
| power-mgmt-001 | public | compile_only | 5 | 0 (0%) | 1 (20%) | 1 / 1 / 2 / 0 |
| esp-adc-001 | private | static | 9 | 2 (22%) | 2 (22%) | 4 / 1 / 2 / 0 |
| ble-010 | private | compile_only | 13 | 3 (23%) | 3 (23%) | 2 / 3 / 4 / 1 |
| esp-ble-001 | private | static | 12 | 2 (17%) | 3 (25%) | 2 / 0 / 7 / 0 |
| esp-sleep-001 | private | static | 8 | 2 (25%) | 2 (25%) | 4 / 0 / 2 / 0 |
| spi-i2c-007 | public | compile_only | 8 | 1 (12%) | 2 (25%) | 4 / 0 / 2 / 0 |
| spi-i2c-009 | private | compile_only | 8 | 1 (12%) | 2 (25%) | 6 / 0 / 0 / 0 |
| storage-012 | public | executed | 8 | 0 (0%) | 2 (25%) | 2 / 1 / 3 / 0 |
| uart-003 | private | compile_only | 12 | 2 (17%) | 3 (25%) | 7 / 0 / 2 / 0 |
| yocto-014 | private | static | 12 | 3 (25%) | 3 (25%) | 3 / 0 / 6 / 0 |
| ble-001 | public | compile_only | 11 | 2 (18%) | 3 (27%) | 2 / 2 / 4 / 0 |
| memory-opt-010 | private | executed | 7 | 1 (14%) | 2 (29%) | 0 / 1 / 4 / 0 |
| ble-002 | public | compile_only | 10 | 2 (20%) | 3 (30%) | 4 / 2 / 1 / 0 |
| memory-opt-004 | public | executed_output | 10 | 3 (30%) | 3 (30%) | 1 / 0 / 6 / 0 |
| yocto-007 | public | static | 10 | 3 (30%) | 3 (30%) | 0 / 0 / 7 / 0 |
| yocto-013 | private | static | 10 | 3 (30%) | 3 (30%) | 3 / 0 / 4 / 0 |
| ble-004 | public | compile_only | 13 | 2 (15%) | 4 (31%) | 2 / 3 / 4 / 0 |
| ota-002 | public | compile_only | 6 | 2 (33%) | 2 (33%) | 0 / 3 / 1 / 0 |
| power-mgmt-009 | private | compile_only | 6 | 1 (17%) | 2 (33%) | 4 / 0 / 0 / 0 |
| spi-i2c-008 | public | compile_only | 9 | 2 (22%) | 3 (33%) | 1 / 0 / 5 / 0 |
| stm32-adc-001 | private | static | 12 | 1 (8%) | 4 (33%) | 6 / 0 / 2 / 0 |
| yocto-003 | public | static | 9 | 3 (33%) | 3 (33%) | 2 / 0 / 4 / 0 |
| ble-007 | public | compile_only | 11 | 2 (18%) | 4 (36%) | 3 / 1 / 3 / 0 |
| esp-spi-001 | public | static | 11 | 1 (9%) | 4 (36%) | 7 / 0 / 0 / 0 |
| networking-003 | public | compile_only | 11 | 2 (18%) | 4 (36%) | 6 / 1 / 0 / 0 |
| networking-008 | public | compile_only | 11 | 2 (18%) | 4 (36%) | 7 / 0 / 0 / 0 |
| linux-driver-002 | public | static | 8 | 3 (38%) | 3 (38%) | 2 / 1 / 2 / 0 |
| spi-i2c-003 | public | compile_only | 8 | 2 (25%) | 3 (38%) | 5 / 0 / 0 / 0 |
| threading-011 | public | executed | 8 | 2 (25%) | 3 (38%) | 2 / 1 / 2 / 0 |
| yocto-004 | public | static | 8 | 3 (38%) | 3 (38%) | 1 / 0 / 4 / 0 |
| stm32-uart-001 | public | static | 13 | 3 (23%) | 5 (38%) | 6 / 0 / 2 / 0 |
| memory-opt-001 | public | executed | 10 | 3 (30%) | 4 (40%) | 3 / 2 / 1 / 0 |
| sensor-driver-005 | public | l1_skipped | 10 | 3 (30%) | 4 (40%) | 3 / 0 / 3 / 0 |
| stm32-i2c-001 | public | static | 10 | 2 (20%) | 4 (40%) | 6 / 0 / 0 / 0 |
| storage-013 | public | compile_only | 10 | 3 (30%) | 4 (40%) | 3 / 1 / 2 / 0 |
| yocto-006 | public | static | 10 | 4 (40%) | 4 (40%) | 3 / 0 / 3 / 0 |
| ble-005 | public | compile_only | 14 | 2 (14%) | 6 (43%) | 1 / 3 / 4 / 0 |
| boot-uboot-003 | public | static | 14 | 6 (43%) | 6 (43%) | 5 / 0 / 3 / 0 |
| isr-concurrency-011 | public | executed | 7 | 1 (14%) | 3 (43%) | 1 / 1 / 2 / 0 |
| memory-opt-003 | public | executed | 14 | 4 (29%) | 6 (43%) | 5 / 3 / 0 / 0 |
| power-mgmt-002 | public | compile_only | 7 | 3 (43%) | 3 (43%) | 1 / 0 / 3 / 0 |
| dma-004 | public | compile_only | 9 | 1 (11%) | 4 (44%) | 1 / 1 / 3 / 0 |
| isr-concurrency-004 | public | executed | 9 | 4 (44%) | 4 (44%) | 5 / 0 / 0 / 0 |
| sensor-driver-008 | public | executed | 9 | 1 (11%) | 4 (44%) | 2 / 0 / 3 / 0 |
| spi-i2c-002 | public | compile_only | 9 | 3 (33%) | 4 (44%) | 3 / 0 / 2 / 0 |
| linux-userspace-006 | public | static | 13 | 3 (23%) | 6 (46%) | 7 / 0 / 0 / 0 |
| stm32-dma-001 | private | static | 13 | 2 (15%) | 6 (46%) | 4 / 0 / 3 / 0 |
| ble-003 | public | compile_only | 14 | 4 (29%) | 7 (50%) | 4 / 0 / 3 / 0 |
| isr-concurrency-009 | private | executed | 6 | 2 (33%) | 3 (50%) | 0 / 1 / 2 / 0 |
| linux-driver-008 | public | static | 8 | 3 (38%) | 4 (50%) | 1 / 1 / 2 / 0 |
| networking-001 | public | compile_only | 10 | 1 (10%) | 5 (50%) | 5 / 0 / 0 / 0 |
| networking-007 | public | compile_only | 10 | 1 (10%) | 5 (50%) | 3 / 1 / 1 / 0 |
| ota-007 | public | l1_skipped | 12 | 3 (25%) | 6 (50%) | 1 / 2 / 3 / 0 |
| sensor-driver-006 | public | l1_skipped | 10 | 3 (30%) | 5 (50%) | 4 / 0 / 1 / 0 |
| sensor-driver-009 | private | compile_only | 10 | 3 (30%) | 5 (50%) | 4 / 0 / 1 / 0 |
| sensor-driver-010 | private | compile_only | 12 | 1 (8%) | 6 (50%) | 4 / 0 / 2 / 0 |
| spi-i2c-010 | private | compile_only | 6 | 1 (17%) | 3 (50%) | 3 / 0 / 0 / 0 |
| stm32-freertos-001 | public | static | 8 | 3 (38%) | 4 (50%) | 3 / 0 / 1 / 0 |
| stm32-gpio-001 | public | static | 10 | 2 (20%) | 5 (50%) | 5 / 0 / 0 / 0 |
| threading-012 | public | executed | 6 | 3 (50%) | 3 (50%) | 2 / 0 / 1 / 0 |
| uart-002 | public | executed | 2 | 1 (50%) | 1 (50%) | 1 / 0 / 0 / 0 |
| yocto-001 | public | static | 10 | 5 (50%) | 5 (50%) | 4 / 0 / 1 / 0 |
| yocto-010 | public | static | 12 | 6 (50%) | 6 (50%) | 2 / 0 / 4 / 0 |
| esp-nvs-001 | private | static | 13 | 5 (38%) | 7 (54%) | 3 / 1 / 2 / 0 |
| linux-driver-015 | public | static | 13 | 5 (38%) | 7 (54%) | 5 / 0 / 1 / 0 |
| stm32-lowpower-001 | private | static | 11 | 5 (45%) | 6 (55%) | 4 / 0 / 1 / 0 |
| stm32-timer-001 | private | static | 11 | 6 (55%) | 6 (55%) | 5 / 0 / 0 / 0 |
| timer-006 | public | executed | 11 | 4 (36%) | 6 (55%) | 1 / 0 / 4 / 0 |
| isr-concurrency-012 | public | compile_only | 9 | 3 (33%) | 5 (56%) | 1 / 0 / 3 / 0 |
| linux-userspace-008 | public | static | 9 | 5 (56%) | 5 (56%) | 2 / 0 / 2 / 0 |
| storage-010 | private | executed | 9 | 1 (11%) | 5 (56%) | 1 / 1 / 2 / 0 |
| watchdog-003 | public | compile_only | 9 | 3 (33%) | 5 (56%) | 2 / 1 / 1 / 0 |
| kconfig-008 | public | compile_only | 7 | 4 (57%) | 4 (57%) | 3 / 0 / 0 / 0 |
| memory-opt-002 | public | compile_only | 7 | 4 (57%) | 4 (57%) | 2 / 0 / 1 / 0 |
| memory-opt-006 | public | l1_skipped | 7 | 2 (29%) | 4 (57%) | 1 / 1 / 1 / 0 |
| networking-kernel-004 | public | static | 14 | 4 (29%) | 8 (57%) | 6 / 0 / 0 / 0 |
| watchdog-006 | public | compile_only | 7 | 3 (43%) | 4 (57%) | 1 / 1 / 1 / 0 |
| esp-wifi-001 | public | static | 12 | 4 (33%) | 7 (58%) | 1 / 1 / 3 / 0 |
| linux-driver-001 | public | static | 12 | 3 (25%) | 7 (58%) | 1 / 1 / 3 / 0 |
| esp-i2c-001 | public | static | 10 | 2 (20%) | 6 (60%) | 4 / 0 / 0 / 0 |
| gpio-basic-010 | private | compile_only | 10 | 4 (40%) | 6 (60%) | 2 / 2 / 0 / 0 |
| linux-driver-007 | public | static | 10 | 3 (30%) | 6 (60%) | 3 / 1 / 0 / 0 |
| linux-userspace-003 | public | static | 10 | 6 (60%) | 6 (60%) | 4 / 0 / 0 / 0 |
| memory-opt-005 | public | executed | 10 | 5 (50%) | 6 (60%) | 2 / 1 / 1 / 0 |
| memory-opt-008 | public | compile_only | 10 | 6 (60%) | 6 (60%) | 0 / 0 / 4 / 0 |
| ota-003 | public | l1_skipped | 10 | 6 (60%) | 6 (60%) | 3 / 1 / 0 / 0 |
| storage-006 | public | executed_tests | 10 | 3 (30%) | 6 (60%) | 1 / 2 / 1 / 0 |
| timer-003 | public | executed_tests | 10 | 6 (60%) | 6 (60%) | 3 / 0 / 0 / 1 |
| timer-010 | private | executed | 5 | 3 (60%) | 3 (60%) | 1 / 0 / 1 / 0 |
| yocto-002 | public | static | 10 | 6 (60%) | 6 (60%) | 4 / 0 / 0 / 0 |
| ble-008 | public | compile_only | 13 | 6 (46%) | 8 (62%) | 1 / 2 / 2 / 0 |
| threading-008 | public | executed_tests | 13 | 8 (62%) | 8 (62%) | 2 / 0 / 3 / 0 |
| networking-010 | private | executed | 8 | 4 (50%) | 5 (62%) | 0 / 2 / 1 / 0 |
| power-mgmt-008 | public | l1_skipped | 8 | 5 (62%) | 5 (62%) | 2 / 0 / 1 / 0 |
| pwm-001 | public | compile_only | 8 | 3 (38%) | 5 (62%) | 2 / 0 / 1 / 0 |
| stm32-freertos-002 | private | static | 8 | 3 (38%) | 5 (62%) | 3 / 0 / 0 / 0 |
| watchdog-002 | public | compile_only | 8 | 3 (38%) | 5 (62%) | 2 / 0 / 1 / 0 |
| yocto-005 | public | static | 8 | 5 (62%) | 5 (62%) | 2 / 0 / 1 / 0 |
| yocto-011 | public | static | 8 | 5 (62%) | 5 (62%) | 0 / 0 / 3 / 0 |
| sensor-driver-007 | public | compile_only | 11 | 2 (18%) | 7 (64%) | 3 / 0 / 1 / 0 |
| networking-005 | public | compile_only | 14 | 5 (36%) | 9 (64%) | 4 / 1 / 0 / 0 |
| ble-009 | private | compile_only | 12 | 5 (42%) | 8 (67%) | 1 / 2 / 1 / 0 |
| dma-002 | public | compile_only | 9 | 4 (44%) | 6 (67%) | 2 / 0 / 1 / 0 |
| dma-011 | public | executed_tests | 9 | 6 (67%) | 6 (67%) | 2 / 0 / 1 / 0 |
| esp-timer-001 | public | static | 9 | 1 (11%) | 6 (67%) | 1 / 1 / 1 / 0 |
| isr-concurrency-006 | public | executed | 6 | 3 (50%) | 4 (67%) | 0 / 1 / 1 / 0 |
| networking-004 | public | compile_only | 12 | 4 (33%) | 8 (67%) | 3 / 0 / 1 / 0 |
| ota-011 | public | compile_only | 6 | 2 (33%) | 4 (67%) | 0 / 2 / 0 / 0 |
| sensor-driver-002 | public | l1_skipped | 9 | 4 (44%) | 6 (67%) | 2 / 0 / 1 / 0 |
| spi-i2c-005 | public | compile_only | 9 | 5 (56%) | 6 (67%) | 3 / 0 / 0 / 0 |
| yocto-009 | public | static | 9 | 6 (67%) | 6 (67%) | 1 / 0 / 2 / 0 |
| dma-006 | public | executed_tests | 13 | 3 (23%) | 9 (69%) | 4 / 0 / 0 / 0 |
| linux-driver-013 | public | static | 13 | 7 (54%) | 9 (69%) | 2 / 0 / 2 / 0 |
| networking-009 | private | compile_only | 13 | 6 (46%) | 9 (69%) | 2 / 0 / 2 / 0 |
| dma-007 | public | compile_only | 10 | 3 (30%) | 7 (70%) | 3 / 0 / 0 / 0 |
| dma-009 | public | executed_output | 10 | 1 (10%) | 7 (70%) | 0 / 1 / 2 / 0 |
| isr-concurrency-003 | public | executed | 10 | 4 (40%) | 7 (70%) | 0 / 0 / 3 / 0 |
| storage-009 | private | executed | 10 | 2 (20%) | 7 (70%) | 0 / 2 / 1 / 0 |
| yocto-008 | public | static | 10 | 7 (70%) | 7 (70%) | 2 / 0 / 1 / 0 |
| boot-006 | public | compile_only | 7 | 5 (71%) | 5 (71%) | 1 / 0 / 1 / 0 |
| boot-007 | public | compile_only | 7 | 5 (71%) | 5 (71%) | 0 / 0 / 2 / 0 |
| dma-012 | public | executed_tests | 14 | 5 (36%) | 10 (71%) | 3 / 1 / 0 / 0 |
| ota-001 | public | compile_only | 7 | 1 (14%) | 5 (71%) | 0 / 1 / 1 / 0 |
| sensor-driver-001 | public | compile_only | 7 | 3 (43%) | 5 (71%) | 1 / 1 / 0 / 0 |
| threading-014 | public | compile_only | 7 | 3 (43%) | 5 (71%) | 1 / 0 / 1 / 0 |
| timer-002 | public | executed_tests | 7 | 5 (71%) | 5 (71%) | 1 / 1 / 0 / 0 |
| watchdog-001 | public | compile_only | 7 | 4 (57%) | 5 (71%) | 1 / 1 / 0 / 0 |
| watchdog-009 | private | compile_only | 7 | 5 (71%) | 5 (71%) | 1 / 1 / 0 / 0 |
| boot-001 | public | compile_only | 11 | 6 (55%) | 8 (73%) | 1 / 0 / 2 / 0 |
| dma-001 | public | executed | 11 | 3 (27%) | 8 (73%) | 2 / 0 / 1 / 0 |
| dma-010 | private | compile_only | 11 | 4 (36%) | 8 (73%) | 2 / 0 / 1 / 0 |
| linux-driver-005 | public | static | 11 | 4 (36%) | 8 (73%) | 2 / 0 / 1 / 0 |
| networking-002 | public | compile_only | 11 | 2 (18%) | 8 (73%) | 2 / 1 / 0 / 0 |
| ota-008 | public | compile_only | 11 | 0 (0%) | 8 (73%) | 2 / 0 / 1 / 0 |
| threading-002 | public | executed_tests | 11 | 5 (45%) | 8 (73%) | 2 / 1 / 0 / 0 |
| watchdog-007 | public | compile_only | 11 | 2 (18%) | 8 (73%) | 1 / 1 / 1 / 0 |
| networking-kernel-001 | public | static | 15 | 7 (47%) | 11 (73%) | 2 / 1 / 1 / 0 |
| esp-ota-001 | private | static | 4 | 2 (50%) | 3 (75%) | 1 / 0 / 0 / 0 |
| gpio-basic-006 | public | executed_tests | 12 | 8 (67%) | 9 (75%) | 3 / 0 / 0 / 0 |
| isr-concurrency-002 | public | executed | 8 | 5 (62%) | 6 (75%) | 0 / 1 / 1 / 0 |
| isr-concurrency-005 | public | executed | 8 | 6 (75%) | 6 (75%) | 0 / 1 / 1 / 0 |
| isr-concurrency-010 | private | executed | 8 | 3 (38%) | 6 (75%) | 2 / 0 / 0 / 0 |
| linux-userspace-001 | public | static | 12 | 5 (42%) | 9 (75%) | 1 / 0 / 2 / 0 |
| linux-userspace-002 | public | static | 12 | 6 (50%) | 9 (75%) | 2 / 0 / 1 / 0 |
| memory-opt-009 | private | executed | 8 | 1 (12%) | 6 (75%) | 0 / 1 / 1 / 0 |
| storage-001 | public | executed_tests | 12 | 7 (58%) | 9 (75%) | 3 / 0 / 0 / 0 |
| threading-001 | public | executed_tests | 8 | 6 (75%) | 6 (75%) | 1 / 0 / 1 / 0 |
| threading-013 | public | executed | 4 | 1 (25%) | 3 (75%) | 0 / 0 / 1 / 0 |
| watchdog-008 | public | compile_only | 8 | 4 (50%) | 6 (75%) | 2 / 0 / 0 / 0 |
| ota-005 | public | l1_skipped | 13 | 1 (8%) | 10 (77%) | 2 / 1 / 0 / 0 |
| ota-010 | private | compile_only | 13 | 3 (23%) | 10 (77%) | 1 / 0 / 2 / 0 |
| stm32-spi-001 | public | static | 13 | 4 (31%) | 10 (77%) | 3 / 0 / 0 / 0 |
| timer-007 | public | compile_only | 13 | 8 (62%) | 10 (77%) | 2 / 0 / 0 / 1 |
| device-tree-001 | public | compile_only | 9 | 7 (78%) | 7 (78%) | 2 / 0 / 0 / 0 |
| device-tree-009 | private | compile_only | 9 | 7 (78%) | 7 (78%) | 1 / 0 / 1 / 0 |
| device-tree-010 | private | compile_only | 9 | 7 (78%) | 7 (78%) | 1 / 0 / 1 / 0 |
| dma-003 | public | compile_only | 9 | 2 (22%) | 7 (78%) | 2 / 0 / 0 / 0 |
| linux-driver-017 | private | static | 9 | 5 (56%) | 7 (78%) | 0 / 1 / 1 / 0 |
| memory-opt-007 | public | executed_tests | 9 | 6 (67%) | 7 (78%) | 0 / 0 / 2 / 0 |
| timer-001 | public | executed_tests | 9 | 7 (78%) | 7 (78%) | 1 / 1 / 0 / 0 |
| timer-009 | private | executed_tests | 9 | 7 (78%) | 7 (78%) | 1 / 1 / 0 / 0 |
| linux-driver-004 | public | static | 14 | 5 (36%) | 11 (79%) | 2 / 0 / 1 / 0 |
| spi-i2c-004 | public | compile_only | 14 | 2 (14%) | 11 (79%) | 3 / 0 / 0 / 0 |
| adc-001 | public | executed_tests | 10 | 8 (80%) | 8 (80%) | 1 / 1 / 0 / 0 |
| boot-005 | public | compile_only | 5 | 4 (80%) | 4 (80%) | 0 / 0 / 1 / 0 |
| kconfig-003 | public | compile_only | 5 | 4 (80%) | 4 (80%) | 0 / 0 / 1 / 0 |
| kconfig-009 | private | compile_only | 5 | 4 (80%) | 4 (80%) | 1 / 0 / 0 / 0 |
| linux-driver-006 | public | static | 10 | 4 (40%) | 8 (80%) | 2 / 0 / 0 / 0 |
| ota-rauc-001 | public | static | 15 | 12 (80%) | 12 (80%) | 3 / 0 / 0 / 0 |
| sensor-driver-004 | public | executed_tests | 10 | 5 (50%) | 8 (80%) | 2 / 0 / 0 / 0 |
| threading-009 | private | executed_tests | 10 | 3 (30%) | 8 (80%) | 1 / 0 / 1 / 0 |
| linux-driver-016 | public | static | 16 | 7 (44%) | 13 (81%) | 2 / 0 / 1 / 0 |
| linux-driver-014 | public | static | 11 | 7 (64%) | 9 (82%) | 1 / 0 / 1 / 0 |
| ota-006 | public | l1_skipped | 11 | 2 (18%) | 9 (82%) | 1 / 1 / 0 / 0 |
| ota-rauc-002 | public | static | 11 | 9 (82%) | 9 (82%) | 1 / 0 / 1 / 0 |
| ota-swupdate-001 | public | static | 11 | 9 (82%) | 9 (82%) | 2 / 0 / 0 / 0 |
| boot-008 | public | compile_only | 6 | 5 (83%) | 5 (83%) | 0 / 0 / 1 / 0 |
| dma-005 | public | executed_tests | 12 | 5 (42%) | 10 (83%) | 2 / 0 / 0 / 0 |
| networking-006 | public | compile_only | 12 | 5 (42%) | 10 (83%) | 2 / 0 / 0 / 0 |
| power-mgmt-004 | public | compile_only | 6 | 2 (33%) | 5 (83%) | 0 / 1 / 0 / 0 |
| power-mgmt-006 | public | compile_only | 6 | 2 (33%) | 5 (83%) | 0 / 0 / 0 / 1 |
| spi-i2c-001 | public | compile_only | 6 | 4 (67%) | 5 (83%) | 1 / 0 / 0 / 0 |
| storage-005 | public | executed_tests | 12 | 5 (42%) | 10 (83%) | 0 / 1 / 1 / 0 |
| threading-006 | public | executed | 6 | 3 (50%) | 5 (83%) | 0 / 0 / 1 / 0 |
| timer-004 | public | executed_tests | 6 | 5 (83%) | 5 (83%) | 0 / 1 / 0 / 0 |
| linux-driver-010 | public | static | 13 | 6 (46%) | 11 (85%) | 1 / 0 / 1 / 0 |
| networking-kernel-003 | public | static | 13 | 4 (31%) | 11 (85%) | 2 / 0 / 0 / 0 |
| watchdog-005 | public | compile_only | 13 | 4 (31%) | 11 (85%) | 2 / 0 / 0 / 0 |
| boot-uboot-002 | public | static | 20 | 17 (85%) | 17 (85%) | 1 / 0 / 2 / 0 |
| ble-006 | public | compile_only | 14 | 0 (0%) | 12 (86%) | 1 / 1 / 0 / 0 |
| boot-uboot-004 | public | static | 14 | 12 (86%) | 12 (86%) | 0 / 0 / 2 / 0 |
| dma-008 | public | executed_tests | 14 | 5 (36%) | 12 (86%) | 2 / 0 / 0 / 0 |
| linux-driver-003 | public | static | 7 | 4 (57%) | 6 (86%) | 1 / 0 / 0 / 0 |
| linux-userspace-007 | public | static | 14 | 10 (71%) | 12 (86%) | 2 / 0 / 0 / 0 |
| networking-kernel-002 | public | static | 14 | 11 (79%) | 12 (86%) | 0 / 0 / 2 / 0 |
| watchdog-004 | public | compile_only | 7 | 2 (29%) | 6 (86%) | 1 / 0 / 0 / 0 |
| device-tree-003 | public | compile_only | 8 | 7 (88%) | 7 (88%) | 0 / 0 / 1 / 0 |
| linux-driver-018 | private | static | 8 | 3 (38%) | 7 (88%) | 0 / 0 / 1 / 0 |
| linux-userspace-004 | public | static | 8 | 7 (88%) | 7 (88%) | 1 / 0 / 0 / 0 |
| power-mgmt-007 | public | compile_only | 8 | 4 (50%) | 7 (88%) | 1 / 0 / 0 / 0 |
| power-mgmt-010 | private | compile_only | 8 | 4 (50%) | 7 (88%) | 0 / 0 / 1 / 0 |
| security-002 | public | executed_tests | 8 | 3 (38%) | 7 (88%) | 1 / 0 / 0 / 0 |
| sensor-driver-003 | public | executed_tests | 8 | 5 (62%) | 7 (88%) | 1 / 0 / 0 / 0 |
| threading-007 | public | executed | 8 | 4 (50%) | 7 (88%) | 0 / 0 / 1 / 0 |
| device-tree-002 | public | compile_only | 9 | 8 (89%) | 8 (89%) | 1 / 0 / 0 / 0 |
| gpio-basic-001 | public | executed_tests | 9 | 8 (89%) | 8 (89%) | 1 / 0 / 0 / 0 |
| memory-opt-012 | public | executed_tests | 9 | 8 (89%) | 8 (89%) | 1 / 0 / 0 / 0 |
| networking-kernel-005 | public | static | 9 | 7 (78%) | 8 (89%) | 0 / 1 / 0 / 0 |
| power-mgmt-003 | public | compile_only | 9 | 1 (11%) | 8 (89%) | 0 / 0 / 1 / 0 |
| security-003 | public | executed_tests | 9 | 3 (33%) | 8 (89%) | 1 / 0 / 0 / 0 |
| security-005 | public | executed_tests | 9 | 4 (44%) | 8 (89%) | 1 / 0 / 0 / 0 |
| watchdog-010 | public | compile_only | 9 | 0 (0%) | 8 (89%) | 0 / 1 / 0 / 0 |
| ota-004 | public | compile_only | 10 | 3 (30%) | 9 (90%) | 1 / 0 / 0 / 0 |
| threading-010 | private | executed_tests | 10 | 8 (80%) | 9 (90%) | 0 / 0 / 1 / 0 |
| ota-swupdate-002 | public | static | 11 | 10 (91%) | 10 (91%) | 0 / 0 / 1 / 0 |
| ota-swupdate-004 | public | static | 11 | 8 (73%) | 10 (91%) | 0 / 0 / 1 / 0 |
| threading-003 | public | executed_tests | 11 | 10 (91%) | 10 (91%) | 1 / 0 / 0 / 0 |
| yocto-012 | public | static | 11 | 10 (91%) | 10 (91%) | 1 / 0 / 0 / 0 |
| linux-driver-012 | public | static | 12 | 10 (83%) | 11 (92%) | 1 / 0 / 0 / 0 |
| linux-driver-009 | public | static | 13 | 9 (69%) | 12 (92%) | 0 / 0 / 1 / 0 |
| storage-008 | public | executed_tests | 14 | 8 (57%) | 13 (93%) | 0 / 0 / 1 / 0 |
| boot-003 | public | compile_only | 8 | 7 (88%) | 8 (100%) | 0 / 0 / 0 / 0 |
| boot-004 | public | compile_only | 8 | 8 (100%) | 8 (100%) | 0 / 0 / 0 / 0 |
| boot-009 | private | compile_only | 7 | 5 (71%) | 7 (100%) | 0 / 0 / 0 / 0 |
| boot-010 | private | compile_only | 7 | 7 (100%) | 7 (100%) | 0 / 0 / 0 / 0 |
| boot-uboot-001 | public | static | 5 | 2 (40%) | 5 (100%) | 0 / 0 / 0 / 0 |
| device-tree-004 | public | compile_only | 11 | 11 (100%) | 11 (100%) | 0 / 0 / 0 / 0 |
| device-tree-005 | public | compile_only | 12 | 12 (100%) | 12 (100%) | 0 / 0 / 0 / 0 |
| device-tree-006 | public | compile_only | 9 | 9 (100%) | 9 (100%) | 0 / 0 / 0 / 0 |
| device-tree-007 | public | compile_only | 7 | 7 (100%) | 7 (100%) | 0 / 0 / 0 / 0 |
| device-tree-008 | public | compile_only | 8 | 8 (100%) | 8 (100%) | 0 / 0 / 0 / 0 |
| gpio-basic-005 | public | executed_tests | 11 | 9 (82%) | 11 (100%) | 0 / 0 / 0 / 0 |
| isr-concurrency-001 | public | executed_tests | 8 | 7 (88%) | 8 (100%) | 0 / 0 / 0 / 0 |
| isr-concurrency-007 | public | executed_output | 9 | 6 (67%) | 9 (100%) | 0 / 0 / 0 / 0 |
| isr-concurrency-008 | public | executed_tests | 10 | 9 (90%) | 10 (100%) | 0 / 0 / 0 / 0 |
| kconfig-001 | public | compile_only | 4 | 4 (100%) | 4 (100%) | 0 / 0 / 0 / 0 |
| kconfig-002 | public | compile_only | 7 | 7 (100%) | 7 (100%) | 0 / 0 / 0 / 0 |
| kconfig-004 | public | compile_only | 6 | 5 (83%) | 6 (100%) | 0 / 0 / 0 / 0 |
| kconfig-005 | public | compile_only | 6 | 6 (100%) | 6 (100%) | 0 / 0 / 0 / 0 |
| kconfig-006 | public | compile_only | 7 | 6 (86%) | 7 (100%) | 0 / 0 / 0 / 0 |
| kconfig-007 | public | compile_only | 6 | 6 (100%) | 6 (100%) | 0 / 0 / 0 / 0 |
| kconfig-010 | private | compile_only | 4 | 3 (75%) | 4 (100%) | 0 / 0 / 0 / 0 |
| linux-driver-011 | public | static | 14 | 9 (64%) | 14 (100%) | 0 / 0 / 0 / 0 |
| linux-userspace-005 | public | static | 10 | 10 (100%) | 10 (100%) | 0 / 0 / 0 / 0 |
| ota-swupdate-003 | public | static | 13 | 12 (92%) | 13 (100%) | 0 / 0 / 0 / 0 |
| power-mgmt-005 | public | l1_skipped | 9 | 0 (0%) | 9 (100%) | 0 / 0 / 0 / 0 |
| security-001 | public | executed_tests | 10 | 8 (80%) | 10 (100%) | 0 / 0 / 0 / 0 |
| security-004 | public | executed_tests | 9 | 4 (44%) | 9 (100%) | 0 / 0 / 0 / 0 |
| security-006 | public | executed_tests | 9 | 7 (78%) | 9 (100%) | 0 / 0 / 0 / 0 |
| security-007 | public | executed_tests | 7 | 4 (57%) | 7 (100%) | 0 / 0 / 0 / 0 |
| security-008 | public | executed_tests | 10 | 6 (60%) | 10 (100%) | 0 / 0 / 0 / 0 |
| security-009 | private | executed | 6 | 5 (83%) | 6 (100%) | 0 / 0 / 0 / 0 |
| security-010 | private | executed_tests | 10 | 7 (70%) | 10 (100%) | 0 / 0 / 0 / 0 |
| spi-i2c-006 | public | compile_only | 1 | 1 (100%) | 1 (100%) | 0 / 0 / 0 / 0 |
| storage-002 | public | executed_tests | 10 | 6 (60%) | 10 (100%) | 0 / 0 / 0 / 0 |
| storage-003 | public | executed_tests | 12 | 8 (67%) | 12 (100%) | 0 / 0 / 0 / 0 |
| storage-004 | public | executed_tests | 13 | 7 (54%) | 13 (100%) | 0 / 0 / 0 / 0 |
| storage-007 | public | executed_tests | 11 | 6 (55%) | 11 (100%) | 0 / 0 / 0 / 0 |
| threading-004 | public | executed_tests | 12 | 12 (100%) | 12 (100%) | 0 / 0 / 0 / 0 |
| threading-005 | public | executed_tests | 10 | 10 (100%) | 10 (100%) | 0 / 0 / 0 / 0 |
| timer-005 | public | executed_tests | 11 | 9 (82%) | 11 (100%) | 0 / 0 / 0 / 0 |
| uart-001 | public | executed | 4 | 3 (75%) | 4 (100%) | 0 / 0 / 0 / 0 |

Reproduce: the mutation set and scripts live outside the repo (they contain private-case code); the method is in `plans/PLAN-coverage-bias-audit.md`, stage 5′.
