# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-07 16:19 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 258 |
| Failed | 9 |
| pass@1 | 96.6% |

## Failed Cases (9)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-012` | dma | compile_gate | west_build_docker |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `networking-006` | networking | compile_gate | west_build_docker |
| `storage-003` | storage | compile_gate | west_build_docker |
| `storage-005` | storage | compile_gate | west_build_docker |
| `timer-009` | timer | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 5 | dma-012, networking-006, storage-003, storage-005, timer-009 |
| `kconfig_fragment_valid` | 3 | boot-004, kconfig-002, kconfig-005 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |

## TC Improvement Suggestions

pass@1 is 97% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

