# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-09 15:40 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 251 |
| Failed | 16 |
| pass@1 | 94.0% |

## Failed Cases (16)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-010` | dma | static_heuristic | dma_source_address_valid |
| `dma-012` | dma | compile_gate | west_build_docker |
| `isr-concurrency-010` | isr-concurrency | static_heuristic | single_producer_context |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-010` | kconfig | compile_gate | kconfig_fragment_valid |
| `networking-004` | networking | static_heuristic | uri_path_one_option_per_segment |
| `networking-006` | networking | compile_gate | west_build_docker |
| `ota-003` | ota | static_heuristic | init_failure_aborts |
| `ota-005` | ota | static_heuristic | no_redownload_while_unconfirmed |
| `storage-003` | storage | compile_gate | west_build_docker |
| `storage-005` | storage | compile_gate | west_build_docker |
| `storage-012` | storage | static_heuristic | logging_loop_unbounded |
| `timer-009` | timer | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 5 | dma-012, networking-006, storage-003, storage-005, timer-009 |
| `kconfig_fragment_valid` | 4 | boot-004, kconfig-002, kconfig-005, kconfig-010 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `dma_source_address_valid` | 1 | dma-010 |
| `single_producer_context` | 1 | isr-concurrency-010 |
| `uri_path_one_option_per_segment` | 1 | networking-004 |
| `init_failure_aborts` | 1 | ota-003 |
| `no_redownload_while_unconfirmed` | 1 | ota-005 |
| `logging_loop_unbounded` | 1 | storage-012 |

## TC Improvement Suggestions

pass@1 is 94% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

