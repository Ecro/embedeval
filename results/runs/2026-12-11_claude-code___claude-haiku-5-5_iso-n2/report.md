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
| `ble-008` | ble | static_heuristic | conn_cleanup_on_failed_connect |
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `boot-008` | boot | compile_gate | kconfig_fragment_valid |
| `boot-009` | boot | static_analysis | boot_upgrade_only_enabled |
| `can-bus-001` | can-bus | compile_gate | west_build_docker |
| `can-bus-004` | can-bus | compile_gate | west_build_docker |
| `device-tree-002` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-003` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-005` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `device-tree-008` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-001` | dma | compile_gate | west_build_docker |
| `dma-004` | dma | compile_gate | west_build_docker |
| `dma-006` | dma | compile_gate | west_build_docker |
| `dma-007` | dma | compile_gate | west_build_docker |
| `dma-010` | dma | compile_gate | west_build_docker |
| `dma-011` | dma | compile_gate | west_build_docker |
| `dma-012` | dma | compile_gate | west_build_docker |
| `esp-ble-001` | ble | compile_gate | idf_build |
| `fault-diagnosis-001` | fault-diagnosis | compile_gate | west_build_docker |
| `isr-concurrency-005` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-007` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-010` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | compile_gate | west_build_docker |
| `kconfig-002` | kconfig | static_analysis | bt_enabled |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-010` | kconfig | static_analysis | psa_want_aes_and_sha256 |
| `memory-opt-004` | memory-opt | compile_gate | west_build_docker |
| `memory-opt-008` | memory-opt | compile_gate | kconfig_fragment_valid |
| `networking-008` | networking | compile_gate | west_build_docker |
| `ota-009` | ota | compile_gate | west_build_docker |
| `power-mgmt-001` | power-mgmt | compile_gate | west_build_docker |
| `power-mgmt-004` | power-mgmt | compile_gate | west_build_docker |
| `storage-002` | storage | runtime_execution | hidden_tests |
| `storage-009` | storage | compile_gate | west_build_docker |
| `storage-012` | storage | compile_gate | west_build_docker |
| `threading-002` | threading | compile_gate | west_build_docker |
| `timer-006` | timer | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 23 | can-bus-001, can-bus-004, dma-001, dma-004, dma-006 (+18 more) |
| `kconfig_fragment_valid` | 5 | boot-004, boot-008, kconfig-005, kconfig-006, memory-opt-008 |
| `devicetree_overlay_valid` | 5 | device-tree-002, device-tree-003, device-tree-005, device-tree-007, device-tree-008 |
| `conn_cleanup_on_failed_connect` | 1 | ble-008 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `boot_upgrade_only_enabled` | 1 | boot-009 |
| `idf_build` | 1 | esp-ble-001 |
| `bt_enabled` | 1 | kconfig-002 |
| `psa_want_aes_and_sha256` | 1 | kconfig-010 |
| `hidden_tests` | 1 | storage-002 |

## TC Improvement Suggestions

