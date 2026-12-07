# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-07 16:46 UTC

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
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `security-002` | security | runtime_execution | hidden_tests |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `watchdog-006` | watchdog | compile_gate | west_build_docker |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `kconfig_fragment_valid` | 4 | boot-004, kconfig-002, kconfig-005, kconfig-006 |
| `west_build_docker` | 2 | sensor-driver-010, watchdog-006 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `hidden_tests` | 1 | security-002 |

## TC Improvement Suggestions

pass@1 is 97% — most cases are too easy for this model.

Consider strengthening checks or adding hallucination traps.

