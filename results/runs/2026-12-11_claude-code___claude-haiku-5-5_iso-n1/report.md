# Benchmark Report: claude-code://claude-haiku-5-5

**Date:** 2026-12-11 10:04 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-haiku-5-5 |
| Total Cases | 309 |
| Passed | 266 |
| Failed | 43 |
| pass@1 | 86.1% |

## Failed Cases (43)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `boot-008` | boot | compile_gate | kconfig_fragment_valid |
| `boot-009` | boot | static_analysis | boot_upgrade_only_enabled |
| `can-bus-001` | can-bus | compile_gate | west_build_docker |
| `can-bus-003` | can-bus | compile_gate | west_build_docker |
| `can-bus-004` | can-bus | compile_gate | west_build_docker |
| `device-tree-002` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-004` | device-tree | static_heuristic | transceiver_has_gpio_driver |
| `device-tree-005` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-008` | device-tree | static_heuristic | tx_channel0_request25, rx_channel1_request24 |
| `dma-009` | dma | compile_gate | west_build_docker |
| `dma-010` | dma | compile_gate | west_build_docker |
| `dma-012` | dma | compile_gate | west_build_docker |
| `isr-concurrency-004` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | compile_gate | west_build_docker |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-010` | kconfig | compile_gate | kconfig_fragment_valid |
| `memory-opt-002` | memory-opt | compile_gate | kconfig_fragment_valid |
| `memory-opt-004` | memory-opt | compile_gate | west_build_docker |
| `memory-opt-005` | memory-opt | compile_gate | west_build_docker |
| `memory-opt-008` | memory-opt | compile_gate | kconfig_fragment_valid |
| `modbus-003` | modbus | runtime_execution | hidden_tests |
| `networking-009` | networking | compile_gate | west_build_docker |
| `ota-005` | ota | compile_gate | west_build_docker |
| `ota-006` | ota | runtime_execution | output_validation |
| `ota-009` | ota | compile_gate | west_build_docker |
| `power-mgmt-001` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-004` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-005` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-010` | power-mgmt | static_heuristic | device_starts_suspended |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `stm32-adc-001` | sensor-driver | compile_gate | stm32_build |
| `stm32-freertos-002` | isr-concurrency | compile_gate | stm32_build |
| `stm32-lowpower-001` | power-mgmt | compile_gate | stm32_build |
| `storage-009` | storage | compile_gate | west_build_docker |
| `threading-013` | threading | compile_gate | west_build_docker |
| `watchdog-004` | watchdog | compile_gate | west_build_docker |
| `watchdog-010` | watchdog | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 22 | can-bus-001, can-bus-003, can-bus-004, dma-009, dma-010 (+17 more) |
| `kconfig_fragment_valid` | 8 | boot-004, boot-008, kconfig-002, kconfig-005, kconfig-006 (+3 more) |
| `devicetree_overlay_valid` | 3 | device-tree-002, device-tree-005, device-tree-007 |
| `stm32_build` | 3 | stm32-adc-001, stm32-freertos-002, stm32-lowpower-001 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `boot_upgrade_only_enabled` | 1 | boot-009 |
| `transceiver_has_gpio_driver` | 1 | device-tree-004 |
| `tx_channel0_request25` | 1 | device-tree-008 |
| `rx_channel1_request24` | 1 | device-tree-008 |
| `hidden_tests` | 1 | modbus-003 |
| `output_validation` | 1 | ota-006 |
| `device_starts_suspended` | 1 | power-mgmt-010 |

## TC Improvement Suggestions

