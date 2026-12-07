# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-07 15:52 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 260 |
| Failed | 7 |
| pass@1 | 97.4% |

## Failed Cases (7)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `storage-012` | storage | compile_gate | west_build_docker |
| `threading-012` | threading | static_heuristic | no_blocking_io_in_sensor |
| `timer-009` | timer | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `kconfig_fragment_valid` | 3 | boot-004, kconfig-002, kconfig-006 |
| `west_build_docker` | 2 | storage-012, timer-009 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `no_blocking_io_in_sensor` | 1 | threading-012 |

## TC Improvement Suggestions

pass@1 is 97% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

