# Per-case solve rates

Models: claude-code://claude-sonnet-5-5. Cases: 267. Saturated (every sample passed): 251. Never passed: 3.

The difficulty labels are the authored ones from `metadata.yaml`; solve rate is reported beside them, not written into them.

## By authored difficulty

| Authored | Cases | Mean solve rate | Saturated |
|----------|-------|-----------------|-----------|
| easy | 29 | 100.0% | 29 |
| medium | 110 | 96.1% | 104 |
| hard | 128 | 96.9% | 118 |

Saturated cases by verification level: compile_only 88, executed 31, executed_output 3, executed_tests 40, l1_skipped 14, static 75.

## Cases that still discriminate

| Case | Solve rate | Authored | Category | Level |
|------|------------|----------|----------|-------|
| boot-004 | 0% | medium | boot | compile_only |
| device-tree-007 | 0% | medium | device-tree | compile_only |
| kconfig-002 | 0% | medium | kconfig | compile_only |
| kconfig-005 | 33% | hard | kconfig | compile_only |
| kconfig-006 | 33% | hard | kconfig | compile_only |
| timer-009 | 33% | medium | timer | executed_tests |
| boot-006 | 67% | hard | boot | compile_only |
| dma-012 | 67% | hard | dma | executed_tests |
| networking-006 | 67% | hard | networking | compile_only |
| security-002 | 67% | medium | security | executed_tests |
| sensor-driver-010 | 67% | hard | sensor-driver | compile_only |
| storage-003 | 67% | medium | storage | executed_tests |
| storage-005 | 67% | hard | storage | executed_tests |
| storage-012 | 67% | hard | storage | executed |
| threading-012 | 67% | hard | threading | executed |
| watchdog-006 | 67% | hard | watchdog | compile_only |
