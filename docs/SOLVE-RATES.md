# Per-case solve rates

Models: claude-code://claude-sonnet-5-5. Cases: 267. Saturated (every sample passed): 242. Never passed: 4.

The difficulty labels are the authored ones from `metadata.yaml`; solve rate is reported beside them, not written into them.

## By authored difficulty

| Authored | Cases | Mean solve rate | Saturated |
|----------|-------|-----------------|-----------|
| easy | 29 | 100.0% | 29 |
| medium | 110 | 94.8% | 100 |
| hard | 128 | 93.8% | 113 |

Saturated cases by verification level: compile_only 87, executed 27, executed_output 4, executed_tests 41, l1_skipped 8, static 75.

## Cases that still discriminate

| Case | Solve rate | Authored | Category | Level |
|------|------------|----------|----------|-------|
| boot-004 | 0% | medium | boot | compile_only |
| device-tree-007 | 0% | medium | device-tree | compile_only |
| kconfig-002 | 0% | medium | kconfig | compile_only |
| kconfig-010 | 0% | hard | kconfig | compile_only |
| dma-010 | 33% | hard | dma | compile_only |
| isr-concurrency-010 | 33% | hard | isr-concurrency | executed |
| kconfig-005 | 33% | hard | kconfig | compile_only |
| kconfig-006 | 33% | hard | kconfig | compile_only |
| networking-009 | 33% | hard | networking | compile_only |
| ota-005 | 33% | hard | ota | l1_skipped |
| storage-012 | 33% | hard | storage | executed |
| timer-009 | 33% | medium | timer | executed_tests |
| boot-006 | 67% | hard | boot | compile_only |
| dma-012 | 67% | hard | dma | executed_tests |
| isr-concurrency-002 | 67% | medium | isr-concurrency | executed |
| networking-004 | 67% | medium | networking | compile_only |
| networking-006 | 67% | hard | networking | compile_only |
| ota-003 | 67% | medium | ota | l1_skipped |
| power-mgmt-001 | 67% | medium | power-mgmt | compile_only |
| security-002 | 67% | medium | security | executed_tests |
| sensor-driver-010 | 67% | hard | sensor-driver | compile_only |
| storage-003 | 67% | medium | storage | executed_tests |
| storage-005 | 67% | hard | storage | executed_tests |
| threading-012 | 67% | hard | threading | executed |
| watchdog-006 | 67% | hard | watchdog | compile_only |
