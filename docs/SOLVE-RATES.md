# Per-case solve rates

Models: claude-code://claude-haiku-5-5, claude-code://claude-sonnet-5-5. Cases: 309. Saturated (every sample passed): 238. Never passed: 3.

The difficulty labels are the authored ones from `metadata.yaml`; solve rate is reported beside them, not written into them.

## By authored difficulty

| Authored | Cases | Mean solve rate | Saturated |
|----------|-------|-----------------|-----------|
| easy | 29 | 93.7% | 23 |
| medium | 120 | 93.1% | 99 |
| hard | 160 | 91.7% | 116 |

Saturated cases by verification level: compile_only 82, executed 22, executed_output 2, executed_tests 73, l1_skipped 5, static 54.

## Cases that still discriminate

| Case | Solve rate | Authored | Category | Level |
|------|------------|----------|----------|-------|
| boot-004 | 0% | medium | boot | compile_only |
| boot-006 | 0% | hard | boot | compile_only |
| device-tree-007 | 0% | medium | device-tree | compile_only |
| dma-012 | 33% | hard | dma | executed_tests |
| kconfig-005 | 33% | hard | kconfig | compile_only |
| boot-008 | 50% | medium | boot | compile_only |
| boot-009 | 50% | hard | boot | compile_only |
| can-bus-001 | 50% | medium | can-bus | executed_tests |
| can-bus-002 | 50% | hard | can-bus | executed_tests |
| can-bus-004 | 50% | medium | can-bus | executed_tests |
| device-tree-002 | 50% | easy | device-tree | compile_only |
| device-tree-005 | 50% | hard | device-tree | compile_only |
| device-tree-008 | 50% | hard | device-tree | compile_only |
| dma-010 | 50% | hard | dma | compile_only |
| kconfig-002 | 50% | medium | kconfig | compile_only |
| kconfig-006 | 50% | hard | kconfig | compile_only |
| kconfig-010 | 50% | hard | kconfig | compile_only |
| memory-opt-004 | 50% | medium | memory-opt | executed_output |
| memory-opt-008 | 50% | hard | memory-opt | compile_only |
| ota-009 | 50% | medium | ota | compile_only |
| power-mgmt-001 | 50% | medium | power-mgmt | compile_only |
| power-mgmt-004 | 50% | medium | power-mgmt | compile_only |
| can-bus-003 | 67% | hard | can-bus | executed_tests |
| dma-004 | 67% | medium | dma | compile_only |
| dma-006 | 67% | hard | dma | executed_tests |
| dma-009 | 67% | hard | dma | executed_output |
| esp-ble-001 | 67% | hard | ble | compile_only |
| isr-concurrency-011 | 67% | hard | isr-concurrency | executed |
| memory-opt-002 | 67% | easy | memory-opt | compile_only |
| modbus-003 | 67% | hard | modbus | executed_tests |
| power-mgmt-003 | 67% | medium | power-mgmt | compile_only |
| power-mgmt-005 | 67% | hard | power-mgmt | compile_only |
| power-mgmt-010 | 67% | easy | power-mgmt | compile_only |
| stm32-lowpower-001 | 67% | hard | power-mgmt | compile_only |
| storage-002 | 67% | easy | storage | executed_tests |
| storage-009 | 67% | medium | storage | executed |
| storage-012 | 67% | hard | storage | executed |
| ble-008 | 83% | hard | ble | compile_only |
| ble-010 | 83% | hard | ble | compile_only |
| device-tree-003 | 83% | easy | device-tree | compile_only |
| device-tree-004 | 83% | medium | device-tree | compile_only |
| dma-001 | 83% | medium | dma | executed |
| dma-005 | 83% | hard | dma | executed_tests |
| dma-007 | 83% | hard | dma | compile_only |
| dma-008 | 83% | hard | dma | executed_tests |
| dma-011 | 83% | hard | dma | executed_tests |
| esp-ota-001 | 83% | hard | ota | compile_only |
| fault-diagnosis-001 | 83% | medium | fault-diagnosis | executed_tests |
| isr-concurrency-004 | 83% | hard | isr-concurrency | executed |
| isr-concurrency-005 | 83% | hard | isr-concurrency | executed |
| isr-concurrency-007 | 83% | hard | isr-concurrency | executed_output |
| isr-concurrency-009 | 83% | medium | isr-concurrency | executed |
| isr-concurrency-010 | 83% | hard | isr-concurrency | executed |
| kconfig-007 | 83% | medium | kconfig | compile_only |
| linux-driver-012 | 83% | hard | linux-driver | static |
| memory-opt-005 | 83% | hard | memory-opt | executed |
| modbus-002 | 83% | hard | modbus | executed_tests |
| networking-008 | 83% | medium | networking | compile_only |
| networking-009 | 83% | hard | networking | compile_only |
| ota-005 | 83% | hard | ota | compile_only |
| ota-006 | 83% | hard | ota | executed_output |
| sensor-driver-010 | 83% | hard | sensor-driver | compile_only |
| stm32-adc-001 | 83% | hard | sensor-driver | compile_only |
| stm32-freertos-002 | 83% | hard | isr-concurrency | compile_only |
| storage-003 | 83% | medium | storage | executed_tests |
| threading-002 | 83% | easy | threading | executed_tests |
| threading-011 | 83% | hard | threading | executed |
| threading-013 | 83% | hard | threading | executed |
| timer-006 | 83% | hard | timer | executed |
| watchdog-004 | 83% | medium | watchdog | compile_only |
| watchdog-010 | 83% | hard | watchdog | compile_only |
