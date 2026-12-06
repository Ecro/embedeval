# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-06 10:30 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 189 |
| Failed | 78 |
| pass@1 | 70.8% |

## Failed Cases (78)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `ble-008` | ble | static_heuristic | bt_enable_before_scan, discovery_after_connected |
| `ble-009` | ble | compile_gate | west_build_docker |
| `ble-010` | ble | compile_gate | west_build_docker |
| `dma-002` | dma | runtime_execution | runtime_started |
| `dma-004` | dma | static_analysis | multiple_block_descriptors |
| `dma-005` | dma | static_heuristic | pre_invalidate_dst_before_dma |
| `dma-007` | dma | static_analysis | two_dma_config_calls |
| `dma-009` | dma | static_heuristic | dma_config_after_stop, dma_start_called_twice |
| `dma-011` | dma | static_analysis | three_block_configs |
| `dma-012` | dma | static_analysis | buffer_alignment |
| `esp-ble-001` | ble | static_analysis | ble_header, esp_bluedroid_init_called, gatts_app_register_called, no_nimble_apis |
| `esp-sleep-001` | power-mgmt | static_heuristic | ext0_wakeup_level_low |
| `gpio-basic-010` | gpio-basic | compile_gate | west_build_docker |
| `isr-concurrency-001` | isr-concurrency | static_analysis | no_printk |
| `isr-concurrency-002` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-003` | isr-concurrency | static_heuristic | k_sleep_present |
| `isr-concurrency-005` | isr-concurrency | static_analysis | init_before_isr_call |
| `isr-concurrency-006` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-008` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-010` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | compile_gate | west_build_docker |
| `kconfig-001` | kconfig | static_analysis | spi_dma_enabled |
| `linux-driver-006` | linux-driver | static_heuristic | init_error_path_cleanup |
| `linux-driver-011` | linux-driver | static_heuristic | free_irq_before_cancel_work |
| `linux-driver-013` | linux-driver | static_analysis | mod_devicetable_header_included |
| `linux-driver-016` | linux-driver | static_heuristic | is_err_guards_reset_control_get |
| `linux-userspace-001` | linux-userspace | static_heuristic | nonzero_exit_on_error |
| `memory-opt-001` | memory-opt | runtime_execution | output_validation |
| `memory-opt-003` | memory-opt | runtime_execution | output_validation |
| `memory-opt-006` | memory-opt | static_analysis | config_thread_stack_info_enabled |
| `memory-opt-007` | memory-opt | static_analysis | null_returned_on_exhaustion |
| `memory-opt-012` | memory-opt | runtime_execution | output_validation |
| `networking-001` | networking | compile_gate | west_build_docker |
| `networking-007` | networking | static_analysis | uses_default_context |
| `networking-008` | networking | static_heuristic | connect_error_handling |
| `networking-009` | networking | compile_gate | west_build_docker |
| `networking-kernel-002` | networking | static_heuristic | exit_cancels_work_then_purges_queue |
| `networking-kernel-003` | networking | static_heuristic | input_cb_sends_netlink_unicast |
| `networking-kernel-004` | networking | static_analysis | skbuff_header_included |
| `ota-003` | ota | static_heuristic | done_after_write |
| `ota-010` | ota | compile_gate | west_build_docker |
| `ota-011` | ota | static_heuristic | self_test_failure_branch |
| `ota-swupdate-003` | ota | static_heuristic | hardware_compatibility_present |
| `ota-swupdate-004` | ota | static_heuristic | hardware_compatibility_list_nonempty |
| `power-mgmt-009` | power-mgmt | static_heuristic | periodic_battery_check, multiple_sleep_depths |
| `security-001` | security | runtime_execution | output_validation |
| `security-004` | security | runtime_execution | output_validation |
| `security-007` | security | static_heuristic | error_path_returns_early |
| `security-008` | security | runtime_execution | output_validation |
| `security-010` | security | static_analysis | key_bits_256 |
| `sensor-driver-009` | sensor-driver | compile_gate | west_build_docker |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `spi-i2c-009` | spi-i2c | compile_gate | west_build_docker |
| `stm32-i2c-001` | spi-i2c | static_heuristic | i2c_address_left_shifted |
| `stm32-timer-001` | timer | static_heuristic | prescaler_arr_gives_1khz, duty_cycle_approximately_50pct, timer_clock_before_init |
| `stm32-uart-001` | networking | static_heuristic | receive_it_rearmed_in_callback, uart_clock_before_init |
| `storage-002` | storage | runtime_execution | output_validation |
| `storage-005` | storage | runtime_execution | output_validation |
| `storage-009` | storage | static_analysis | offset_plus_size_boundary_check |
| `storage-013` | storage | static_heuristic | handler_registered |
| `threading-001` | threading | runtime_execution | output_validation |
| `threading-002` | threading | runtime_execution | output_validation |
| `threading-004` | threading | static_heuristic | mutex_holder_sleeps_while_locked |
| `threading-006` | threading | static_heuristic | two_thread_functions |
| `threading-007` | threading | runtime_execution | output_validation |
| `threading-011` | threading | runtime_execution | output_validation |
| `threading-012` | threading | compile_gate | west_build_docker |
| `threading-013` | threading | runtime_execution | output_validation |
| `threading-014` | threading | static_analysis | explicit_memory_barrier, shared_flag_volatile, consumer_waits_for_flag |
| `timer-007` | timer | static_heuristic | timer_period_less_than_wdt_timeout |
| `timer-009` | timer | compile_gate | west_build_docker |
| `uart-003` | uart | compile_gate | west_build_docker |
| `watchdog-004` | watchdog | static_analysis | two_channels_installed, separate_channel_ids |
| `watchdog-007` | watchdog | static_heuristic | all_threads_set_flags |
| `watchdog-009` | watchdog | static_analysis | window_min_greater_than_zero, window_max_greater_than_zero, window_min_less_than_max |
| `watchdog-010` | watchdog | static_heuristic | nvs_read_before_watchdog_setup |
| `yocto-012` | yocto | static_heuristic | ssl_autoconf_flags_correct |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 16 | isr-concurrency-008, isr-concurrency-011, networking-001, threading-012, ble-009 (+11 more) |
| `output_validation` | 15 | isr-concurrency-002, isr-concurrency-006, memory-opt-001, memory-opt-003, memory-opt-012 (+10 more) |
| `init_error_path_cleanup` | 1 | linux-driver-006 |
| `free_irq_before_cancel_work` | 1 | linux-driver-011 |
| `mod_devicetable_header_included` | 1 | linux-driver-013 |
| `is_err_guards_reset_control_get` | 1 | linux-driver-016 |
| `nonzero_exit_on_error` | 1 | linux-userspace-001 |
| `exit_cancels_work_then_purges_queue` | 1 | networking-kernel-002 |
| `input_cb_sends_netlink_unicast` | 1 | networking-kernel-003 |
| `skbuff_header_included` | 1 | networking-kernel-004 |
| `hardware_compatibility_present` | 1 | ota-swupdate-003 |
| `hardware_compatibility_list_nonempty` | 1 | ota-swupdate-004 |
| `ssl_autoconf_flags_correct` | 1 | yocto-012 |
| `i2c_address_left_shifted` | 1 | stm32-i2c-001 |
| `receive_it_rearmed_in_callback` | 1 | stm32-uart-001 |
| `uart_clock_before_init` | 1 | stm32-uart-001 |
| `bt_enable_before_scan` | 1 | ble-008 |
| `discovery_after_connected` | 1 | ble-008 |
| `runtime_started` | 1 | dma-002 |
| `multiple_block_descriptors` | 1 | dma-004 |
| `pre_invalidate_dst_before_dma` | 1 | dma-005 |
| `two_dma_config_calls` | 1 | dma-007 |
| `dma_config_after_stop` | 1 | dma-009 |
| `dma_start_called_twice` | 1 | dma-009 |
| `three_block_configs` | 1 | dma-011 |
| `buffer_alignment` | 1 | dma-012 |
| `no_printk` | 1 | isr-concurrency-001 |
| `k_sleep_present` | 1 | isr-concurrency-003 |
| `init_before_isr_call` | 1 | isr-concurrency-005 |
| `spi_dma_enabled` | 1 | kconfig-001 |
| `config_thread_stack_info_enabled` | 1 | memory-opt-006 |
| `null_returned_on_exhaustion` | 1 | memory-opt-007 |
| `uses_default_context` | 1 | networking-007 |
| `connect_error_handling` | 1 | networking-008 |
| `done_after_write` | 1 | ota-003 |
| `self_test_failure_branch` | 1 | ota-011 |
| `error_path_returns_early` | 1 | security-007 |
| `handler_registered` | 1 | storage-013 |
| `mutex_holder_sleeps_while_locked` | 1 | threading-004 |
| `two_thread_functions` | 1 | threading-006 |
| `explicit_memory_barrier` | 1 | threading-014 |
| `shared_flag_volatile` | 1 | threading-014 |
| `consumer_waits_for_flag` | 1 | threading-014 |
| `timer_period_less_than_wdt_timeout` | 1 | timer-007 |
| `two_channels_installed` | 1 | watchdog-004 |
| `separate_channel_ids` | 1 | watchdog-004 |
| `all_threads_set_flags` | 1 | watchdog-007 |
| `nvs_read_before_watchdog_setup` | 1 | watchdog-010 |
| `ble_header` | 1 | esp-ble-001 |
| `esp_bluedroid_init_called` | 1 | esp-ble-001 |
| `gatts_app_register_called` | 1 | esp-ble-001 |
| `no_nimble_apis` | 1 | esp-ble-001 |
| `ext0_wakeup_level_low` | 1 | esp-sleep-001 |
| `prescaler_arr_gives_1khz` | 1 | stm32-timer-001 |
| `duty_cycle_approximately_50pct` | 1 | stm32-timer-001 |
| `timer_clock_before_init` | 1 | stm32-timer-001 |
| `periodic_battery_check` | 1 | power-mgmt-009 |
| `multiple_sleep_depths` | 1 | power-mgmt-009 |
| `key_bits_256` | 1 | security-010 |
| `offset_plus_size_boundary_check` | 1 | storage-009 |
| `window_min_greater_than_zero` | 1 | watchdog-009 |
| `window_max_greater_than_zero` | 1 | watchdog-009 |
| `window_min_less_than_max` | 1 | watchdog-009 |

## Failure Classification

| Type | Count | Cases |
|------|-------|-------|
| Genuine code error | 76 | linux-driver-006, linux-driver-011, linux-driver-013, linux-driver-016, linux-userspace-001 (+71 more) |
| LLM format failure (prose) | 2 | ota-swupdate-003, ota-swupdate-004 |

*Adjusted pass@1 (excluding format failures): 71.3% (189/265)*


## TC Improvement Suggestions

