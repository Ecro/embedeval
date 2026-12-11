# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-11 10:04 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 309 |
| Passed | 301 |
| Failed | 8 |
| pass@1 | 97.4% |

## Failed Cases (8)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `can-bus-002` | can-bus | compile_gate | west_build_docker |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-012` | dma | compile_gate | west_build_docker |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `power-mgmt-003` | power-mgmt | compile_gate | west_build_docker |
| `storage-003` | storage | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 4 | can-bus-002, dma-012, power-mgmt-003, storage-003 |
| `kconfig_fragment_valid` | 2 | boot-004, kconfig-005 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |

## TC Improvement Suggestions

pass@1 is 97% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

