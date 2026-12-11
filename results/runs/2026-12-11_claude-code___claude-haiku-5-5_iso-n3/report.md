# Benchmark Report: claude-code://claude-haiku-5-5

**Date:** 2026-12-11 10:04 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-haiku-5-5 |
| Total Cases | 309 |
| Passed | 269 |
| Failed | 40 |
| pass@1 | 87.1% |

## Failed Cases (40)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `ble-010` | ble | compile_gate | west_build_docker |
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `boot-008` | boot | compile_gate | kconfig_fragment_valid |
| `boot-009` | boot | static_analysis | boot_upgrade_only_enabled |
| `can-bus-001` | can-bus | compile_gate | west_build_docker |
| `can-bus-003` | can-bus | compile_gate | west_build_docker |
| `can-bus-004` | can-bus | compile_gate | west_build_docker |
| `device-tree-002` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-005` | device-tree | static_heuristic | ctrl_gpios_in_zephyr_user, ctrl_gpios_pins_and_polarity |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-008` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-004` | dma | compile_gate | west_build_docker |
| `dma-005` | dma | compile_gate | west_build_docker |
| `dma-006` | dma | compile_gate | west_build_docker |
| `dma-008` | dma | compile_gate | west_build_docker |
| `dma-009` | dma | compile_gate | west_build_docker |
| `dma-010` | dma | compile_gate | west_build_docker |
| `dma-012` | dma | compile_gate | west_build_docker |
| `esp-ble-001` | ble | compile_gate | idf_build |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-007` | kconfig | static_analysis | bt_coex_enabled |
| `kconfig-010` | kconfig | compile_gate | kconfig_fragment_valid |
| `linux-driver-012` | linux-driver | static_heuristic | thread_handler_sleeps, thread_handler_logs |
| `memory-opt-002` | memory-opt | compile_gate | kconfig_fragment_valid |
| `memory-opt-004` | memory-opt | compile_gate | west_build_docker |
| `memory-opt-008` | memory-opt | compile_gate | kconfig_fragment_valid |
| `modbus-002` | modbus | runtime_execution | hidden_tests |
| `modbus-003` | modbus | runtime_execution | hidden_tests |
| `ota-009` | ota | compile_gate | west_build_docker |
| `power-mgmt-001` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-004` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-005` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-010` | power-mgmt | compile_gate | west_build_docker |
| `stm32-lowpower-001` | power-mgmt | compile_gate | stm32_build |
| `storage-002` | storage | runtime_execution | hidden_tests |
| `storage-012` | storage | compile_gate | west_build_docker |
| `threading-011` | threading | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 19 | ble-010, can-bus-001, can-bus-003, can-bus-004, dma-004 (+14 more) |
| `kconfig_fragment_valid` | 8 | boot-004, boot-008, kconfig-002, kconfig-005, kconfig-006 (+3 more) |
| `devicetree_overlay_valid` | 3 | device-tree-002, device-tree-007, device-tree-008 |
| `hidden_tests` | 3 | modbus-002, modbus-003, storage-002 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `boot_upgrade_only_enabled` | 1 | boot-009 |
| `ctrl_gpios_in_zephyr_user` | 1 | device-tree-005 |
| `ctrl_gpios_pins_and_polarity` | 1 | device-tree-005 |
| `idf_build` | 1 | esp-ble-001 |
| `bt_coex_enabled` | 1 | kconfig-007 |
| `thread_handler_sleeps` | 1 | linux-driver-012 |
| `thread_handler_logs` | 1 | linux-driver-012 |
| `stm32_build` | 1 | stm32-lowpower-001 |

## TC Improvement Suggestions

