# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-11 10:03 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 309 |
| Passed | 304 |
| Failed | 5 |
| pass@1 | 98.4% |

## Failed Cases (5)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `can-bus-002` | can-bus | compile_gate | west_build_docker |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `power-mgmt-003` | power-mgmt | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 2 | can-bus-002, power-mgmt-003 |
| `kconfig_fragment_valid` | 1 | boot-004 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |

## TC Improvement Suggestions

pass@1 is 98% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

