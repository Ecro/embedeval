# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-10 07:15 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 256 |
| Failed | 11 |
| pass@1 | 95.9% |

## Failed Cases (11)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `isr-concurrency-002` | isr-concurrency | static_heuristic | isr_does_not_purge_queue |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-010` | kconfig | compile_gate | kconfig_fragment_valid |
| `networking-009` | networking | static_heuristic | recv_buffer_distinct_from_tmp_buf |
| `power-mgmt-001` | power-mgmt | static_heuristic | pm_callback_registered |
| `storage-012` | storage | compile_gate | west_build_docker |
| `threading-012` | threading | static_heuristic | no_blocking_io_in_sensor |
| `timer-009` | timer | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `kconfig_fragment_valid` | 4 | boot-004, kconfig-002, kconfig-006, kconfig-010 |
| `west_build_docker` | 2 | storage-012, timer-009 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `isr_does_not_purge_queue` | 1 | isr-concurrency-002 |
| `recv_buffer_distinct_from_tmp_buf` | 1 | networking-009 |
| `pm_callback_registered` | 1 | power-mgmt-001 |
| `no_blocking_io_in_sensor` | 1 | threading-012 |

## TC Improvement Suggestions

pass@1 is 96% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

