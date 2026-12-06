# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-06 13:15 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 194 |
| Failed | 73 |
| pass@1 | 72.7% |

## Failed Cases (73)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `ble-008` | ble | static_heuristic | bt_enable_before_scan, conn_unref_in_disconnected |
| `ble-009` | ble | compile_gate | west_build_docker |
| `ble-010` | ble | compile_gate | west_build_docker |
| `device-tree-002` | device-tree | static_heuristic | spi0_parent_enabled |
| `dma-002` | dma | runtime_execution | runtime_started |
| `dma-004` | dma | static_analysis | multiple_block_descriptors |
| `dma-005` | dma | static_heuristic | pre_invalidate_dst_before_dma |
| `dma-007` | dma | runtime_execution | output_validation |
| `dma-009` | dma | static_heuristic | dma_start_called_twice |
| `dma-010` | dma | static_analysis | dma_reload_called |
| `dma-011` | dma | static_analysis | block_count_three |
| `dma-012` | dma | static_analysis | buffer_alignment |
| `esp-sleep-001` | power-mgmt | static_heuristic | ext0_wakeup_level_low |
| `gpio-basic-010` | gpio-basic | compile_gate | west_build_docker |
| `isr-concurrency-001` | isr-concurrency | static_analysis | no_printk |
| `isr-concurrency-002` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-003` | isr-concurrency | static_heuristic | k_sleep_present |
| `isr-concurrency-005` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-006` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-008` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | compile_gate | west_build_docker |
| `linux-driver-006` | linux-driver | static_heuristic | init_error_path_cleanup |
| `linux-driver-010` | linux-driver | static_analysis | cdev_header_included |
| `linux-driver-011` | linux-driver | static_heuristic | free_irq_before_cancel_work |
| `linux-driver-013` | linux-driver | static_analysis | mod_devicetable_header_included |
| `linux-driver-016` | linux-driver | static_heuristic | is_err_guards_reset_control_get, null_check_on_ioremap |
| `linux-driver-017` | linux-driver | static_analysis | gpio_direction_set |
| `linux-userspace-001` | linux-userspace | static_heuristic | nonzero_exit_on_error |
| `memory-opt-001` | memory-opt | runtime_execution | output_validation |
| `memory-opt-003` | memory-opt | runtime_execution | output_validation |
| `memory-opt-006` | memory-opt | static_analysis | config_thread_stack_info_enabled |
| `memory-opt-007` | memory-opt | static_analysis | null_returned_on_exhaustion |
| `memory-opt-012` | memory-opt | runtime_execution | output_validation |
| `networking-008` | networking | static_heuristic | connect_error_handling |
| `networking-009` | networking | compile_gate | west_build_docker |
| `networking-kernel-002` | networking | static_heuristic | exit_cancels_work_then_purges_queue |
| `networking-kernel-003` | networking | static_heuristic | input_cb_sends_netlink_unicast |
| `ota-003` | ota | static_heuristic | done_after_write |
| `ota-006` | ota | static_heuristic | dfu_done_false_on_mismatch |
| `ota-010` | ota | compile_gate | west_build_docker |
| `ota-011` | ota | static_heuristic | self_test_failure_branch |
| `power-mgmt-005` | power-mgmt | static_heuristic | all_three_devices_suspended |
| `power-mgmt-009` | power-mgmt | static_heuristic | periodic_battery_check |
| `security-001` | security | runtime_execution | output_validation |
| `security-004` | security | runtime_execution | output_validation |
| `security-007` | security | static_heuristic | error_path_returns_early |
| `security-008` | security | runtime_execution | output_validation |
| `security-010` | security | static_analysis | key_bits_256 |
| `sensor-driver-009` | sensor-driver | compile_gate | west_build_docker |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `spi-i2c-005` | spi-i2c | static_heuristic | found_count_reported |
| `spi-i2c-009` | spi-i2c | compile_gate | west_build_docker |
| `stm32-i2c-001` | spi-i2c | static_heuristic | i2c_address_left_shifted |
| `stm32-timer-001` | timer | static_heuristic | prescaler_arr_gives_1khz, duty_cycle_approximately_50pct |
| `stm32-uart-001` | networking | static_heuristic | receive_it_rearmed_in_callback, uart_clock_before_init |
| `storage-002` | storage | runtime_execution | output_validation |
| `storage-005` | storage | runtime_execution | output_validation |
| `storage-009` | storage | compile_gate | west_build_docker |
| `storage-013` | storage | static_heuristic | handler_registered |
| `threading-001` | threading | static_heuristic | different_thread_priorities, queue_capacity_positive |
| `threading-004` | threading | static_heuristic | mutex_holder_sleeps_while_locked |
| `threading-007` | threading | runtime_execution | output_validation |
| `threading-011` | threading | runtime_execution | output_validation |
| `threading-012` | threading | compile_gate | west_build_docker |
| `threading-013` | threading | runtime_execution | output_validation |
| `threading-014` | threading | static_analysis | explicit_memory_barrier, shared_flag_volatile, consumer_waits_for_flag |
| `timer-007` | timer | static_heuristic | timer_period_less_than_wdt_timeout |
| `uart-003` | uart | compile_gate | west_build_docker |
| `watchdog-004` | watchdog | static_analysis | two_channels_installed, separate_channel_ids |
| `watchdog-007` | watchdog | static_heuristic | all_threads_set_flags |
| `watchdog-009` | watchdog | static_analysis | window_min_greater_than_zero, window_max_greater_than_zero, window_min_less_than_max |
| `watchdog-010` | watchdog | static_heuristic | nvs_read_before_watchdog_setup |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 15 | isr-concurrency-006, isr-concurrency-008, isr-concurrency-011, threading-012, ble-009 (+10 more) |
| `output_validation` | 14 | dma-007, isr-concurrency-002, isr-concurrency-005, memory-opt-001, memory-opt-003 (+9 more) |
| `init_error_path_cleanup` | 1 | linux-driver-006 |
| `cdev_header_included` | 1 | linux-driver-010 |
| `free_irq_before_cancel_work` | 1 | linux-driver-011 |
| `mod_devicetable_header_included` | 1 | linux-driver-013 |
| `is_err_guards_reset_control_get` | 1 | linux-driver-016 |
| `null_check_on_ioremap` | 1 | linux-driver-016 |
| `nonzero_exit_on_error` | 1 | linux-userspace-001 |
| `exit_cancels_work_then_purges_queue` | 1 | networking-kernel-002 |
| `input_cb_sends_netlink_unicast` | 1 | networking-kernel-003 |
| `i2c_address_left_shifted` | 1 | stm32-i2c-001 |
| `receive_it_rearmed_in_callback` | 1 | stm32-uart-001 |
| `uart_clock_before_init` | 1 | stm32-uart-001 |
| `bt_enable_before_scan` | 1 | ble-008 |
| `conn_unref_in_disconnected` | 1 | ble-008 |
| `spi0_parent_enabled` | 1 | device-tree-002 |
| `runtime_started` | 1 | dma-002 |
| `multiple_block_descriptors` | 1 | dma-004 |
| `pre_invalidate_dst_before_dma` | 1 | dma-005 |
| `dma_start_called_twice` | 1 | dma-009 |
| `block_count_three` | 1 | dma-011 |
| `buffer_alignment` | 1 | dma-012 |
| `no_printk` | 1 | isr-concurrency-001 |
| `k_sleep_present` | 1 | isr-concurrency-003 |
| `config_thread_stack_info_enabled` | 1 | memory-opt-006 |
| `null_returned_on_exhaustion` | 1 | memory-opt-007 |
| `connect_error_handling` | 1 | networking-008 |
| `done_after_write` | 1 | ota-003 |
| `dfu_done_false_on_mismatch` | 1 | ota-006 |
| `self_test_failure_branch` | 1 | ota-011 |
| `all_three_devices_suspended` | 1 | power-mgmt-005 |
| `error_path_returns_early` | 1 | security-007 |
| `found_count_reported` | 1 | spi-i2c-005 |
| `handler_registered` | 1 | storage-013 |
| `different_thread_priorities` | 1 | threading-001 |
| `queue_capacity_positive` | 1 | threading-001 |
| `mutex_holder_sleeps_while_locked` | 1 | threading-004 |
| `explicit_memory_barrier` | 1 | threading-014 |
| `shared_flag_volatile` | 1 | threading-014 |
| `consumer_waits_for_flag` | 1 | threading-014 |
| `timer_period_less_than_wdt_timeout` | 1 | timer-007 |
| `two_channels_installed` | 1 | watchdog-004 |
| `separate_channel_ids` | 1 | watchdog-004 |
| `all_threads_set_flags` | 1 | watchdog-007 |
| `nvs_read_before_watchdog_setup` | 1 | watchdog-010 |
| `gpio_direction_set` | 1 | linux-driver-017 |
| `ext0_wakeup_level_low` | 1 | esp-sleep-001 |
| `prescaler_arr_gives_1khz` | 1 | stm32-timer-001 |
| `duty_cycle_approximately_50pct` | 1 | stm32-timer-001 |
| `dma_reload_called` | 1 | dma-010 |
| `periodic_battery_check` | 1 | power-mgmt-009 |
| `key_bits_256` | 1 | security-010 |
| `window_min_greater_than_zero` | 1 | watchdog-009 |
| `window_max_greater_than_zero` | 1 | watchdog-009 |
| `window_min_less_than_max` | 1 | watchdog-009 |

## TC Improvement Suggestions

