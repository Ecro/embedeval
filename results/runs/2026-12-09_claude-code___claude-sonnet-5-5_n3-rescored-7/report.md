# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-09 15:40 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 253 |
| Failed | 14 |
| pass@1 | 94.8% |

## Failed Cases (14)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-010` | dma | static_heuristic | dma_source_address_valid |
| `isr-concurrency-010` | isr-concurrency | static_heuristic | single_producer_context |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-010` | kconfig | compile_gate | kconfig_fragment_valid |
| `networking-009` | networking | static_heuristic | recv_buffer_distinct_from_tmp_buf |
| `ota-005` | ota | static_heuristic | no_confirm_retry_after_timeout |
| `security-002` | security | runtime_execution | hidden_tests |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `watchdog-006` | watchdog | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `kconfig_fragment_valid` | 5 | boot-004, kconfig-002, kconfig-005, kconfig-006, kconfig-010 |
| `west_build_docker` | 2 | sensor-driver-010, watchdog-006 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `dma_source_address_valid` | 1 | dma-010 |
| `single_producer_context` | 1 | isr-concurrency-010 |
| `recv_buffer_distinct_from_tmp_buf` | 1 | networking-009 |
| `no_confirm_retry_after_timeout` | 1 | ota-005 |
| `hidden_tests` | 1 | security-002 |

## TC Improvement Suggestions

pass@1 is 95% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

