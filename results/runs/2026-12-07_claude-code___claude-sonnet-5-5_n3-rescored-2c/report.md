# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-07 03:55 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 204 |
| Failed | 63 |
| pass@1 | 76.4% |

## Failed Cases (63)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `adc-001` | adc | compile_gate | west_build_docker |
| `ble-008` | ble | static_heuristic | bt_enable_before_scan, conn_unref_in_disconnected |
| `ble-009` | ble | compile_gate | west_build_docker |
| `ble-010` | ble | compile_gate | west_build_docker |
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-006` | boot | static_analysis | hidden_encrypt_rsa_not_assigned |
| `boot-008` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-002` | device-tree | static_heuristic | spi0_parent_enabled |
| `dma-004` | dma | static_analysis | multiple_block_descriptors |
| `dma-005` | dma | static_heuristic | pre_invalidate_dst_before_dma |
| `dma-007` | dma | static_heuristic | different_priority_values |
| `dma-010` | dma | static_analysis | dma_reload_called |
| `esp-sleep-001` | power-mgmt | static_heuristic | ext0_wakeup_level_low |
| `gpio-basic-010` | gpio-basic | compile_gate | west_build_docker |
| `isr-concurrency-001` | isr-concurrency | static_analysis | no_printk |
| `isr-concurrency-002` | isr-concurrency | static_heuristic | message_struct_defined, no_forbidden_apis_in_isr |
| `isr-concurrency-003` | isr-concurrency | static_heuristic | k_sleep_present |
| `isr-concurrency-005` | isr-concurrency | static_heuristic | isr_submits_work, work_handler_does_processing, atomic_counter_in_isr, k_sleep_for_drain |
| `isr-concurrency-006` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-008` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | compile_gate | west_build_docker |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `linux-driver-006` | linux-driver | static_heuristic | init_error_path_cleanup |
| `linux-driver-010` | linux-driver | static_analysis | cdev_header_included |
| `linux-driver-011` | linux-driver | static_heuristic | free_irq_before_cancel_work |
| `linux-driver-013` | linux-driver | static_analysis | mod_devicetable_header_included |
| `linux-driver-016` | linux-driver | static_heuristic | is_err_guards_reset_control_get, null_check_on_ioremap |
| `linux-driver-017` | linux-driver | static_analysis | gpio_direction_set |
| `linux-userspace-001` | linux-userspace | static_heuristic | nonzero_exit_on_error |
| `memory-opt-006` | memory-opt | static_analysis | config_thread_stack_info_enabled |
| `memory-opt-007` | memory-opt | static_analysis | null_returned_on_exhaustion |
| `networking-008` | networking | compile_gate | west_build_docker |
| `networking-009` | networking | compile_gate | west_build_docker |
| `networking-kernel-002` | networking | static_heuristic | exit_cancels_work_then_purges_queue |
| `networking-kernel-003` | networking | static_heuristic | input_cb_sends_netlink_unicast |
| `ota-003` | ota | static_heuristic | done_after_write |
| `ota-006` | ota | static_heuristic | dfu_done_false_on_mismatch |
| `ota-010` | ota | compile_gate | west_build_docker |
| `ota-011` | ota | static_heuristic | self_test_failure_branch |
| `power-mgmt-005` | power-mgmt | static_heuristic | all_three_devices_suspended |
| `power-mgmt-009` | power-mgmt | static_heuristic | periodic_battery_check |
| `security-010` | security | static_analysis | key_bits_256 |
| `sensor-driver-009` | sensor-driver | compile_gate | west_build_docker |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `spi-i2c-005` | spi-i2c | static_heuristic | found_count_reported |
| `spi-i2c-009` | spi-i2c | compile_gate | west_build_docker |
| `stm32-i2c-001` | spi-i2c | static_heuristic | i2c_address_left_shifted |
| `stm32-timer-001` | timer | static_heuristic | prescaler_arr_gives_1khz, duty_cycle_approximately_50pct |
| `stm32-uart-001` | networking | static_heuristic | receive_it_rearmed_in_callback, uart_clock_before_init |
| `storage-007` | storage | compile_gate | west_build_docker |
| `storage-009` | storage | compile_gate | west_build_docker |
| `storage-012` | storage | compile_gate | west_build_docker |
| `storage-013` | storage | static_heuristic | handler_registered |
| `threading-012` | threading | compile_gate | west_build_docker |
| `threading-014` | threading | static_analysis | explicit_memory_barrier, shared_flag_volatile, consumer_waits_for_flag |
| `timer-007` | timer | static_heuristic | timer_period_less_than_wdt_timeout |
| `uart-003` | uart | compile_gate | west_build_docker |
| `watchdog-004` | watchdog | static_analysis | two_channels_installed, separate_channel_ids |
| `watchdog-006` | watchdog | compile_gate | west_build_docker |
| `watchdog-009` | watchdog | static_analysis | window_min_greater_than_zero, window_max_greater_than_zero, window_min_less_than_max |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 20 | adc-001, ble-009, ble-010, gpio-basic-010, isr-concurrency-006 (+15 more) |
| `kconfig_fragment_valid` | 5 | boot-004, boot-008, kconfig-002, kconfig-005, kconfig-006 |
| `bt_enable_before_scan` | 1 | ble-008 |
| `conn_unref_in_disconnected` | 1 | ble-008 |
| `hidden_encrypt_rsa_not_assigned` | 1 | boot-006 |
| `spi0_parent_enabled` | 1 | device-tree-002 |
| `multiple_block_descriptors` | 1 | dma-004 |
| `pre_invalidate_dst_before_dma` | 1 | dma-005 |
| `different_priority_values` | 1 | dma-007 |
| `dma_reload_called` | 1 | dma-010 |
| `ext0_wakeup_level_low` | 1 | esp-sleep-001 |
| `no_printk` | 1 | isr-concurrency-001 |
| `message_struct_defined` | 1 | isr-concurrency-002 |
| `no_forbidden_apis_in_isr` | 1 | isr-concurrency-002 |
| `k_sleep_present` | 1 | isr-concurrency-003 |
| `isr_submits_work` | 1 | isr-concurrency-005 |
| `work_handler_does_processing` | 1 | isr-concurrency-005 |
| `atomic_counter_in_isr` | 1 | isr-concurrency-005 |
| `k_sleep_for_drain` | 1 | isr-concurrency-005 |
| `init_error_path_cleanup` | 1 | linux-driver-006 |
| `cdev_header_included` | 1 | linux-driver-010 |
| `free_irq_before_cancel_work` | 1 | linux-driver-011 |
| `mod_devicetable_header_included` | 1 | linux-driver-013 |
| `is_err_guards_reset_control_get` | 1 | linux-driver-016 |
| `null_check_on_ioremap` | 1 | linux-driver-016 |
| `gpio_direction_set` | 1 | linux-driver-017 |
| `nonzero_exit_on_error` | 1 | linux-userspace-001 |
| `config_thread_stack_info_enabled` | 1 | memory-opt-006 |
| `null_returned_on_exhaustion` | 1 | memory-opt-007 |
| `exit_cancels_work_then_purges_queue` | 1 | networking-kernel-002 |
| `input_cb_sends_netlink_unicast` | 1 | networking-kernel-003 |
| `done_after_write` | 1 | ota-003 |
| `dfu_done_false_on_mismatch` | 1 | ota-006 |
| `self_test_failure_branch` | 1 | ota-011 |
| `all_three_devices_suspended` | 1 | power-mgmt-005 |
| `periodic_battery_check` | 1 | power-mgmt-009 |
| `key_bits_256` | 1 | security-010 |
| `found_count_reported` | 1 | spi-i2c-005 |
| `i2c_address_left_shifted` | 1 | stm32-i2c-001 |
| `prescaler_arr_gives_1khz` | 1 | stm32-timer-001 |
| `duty_cycle_approximately_50pct` | 1 | stm32-timer-001 |
| `receive_it_rearmed_in_callback` | 1 | stm32-uart-001 |
| `uart_clock_before_init` | 1 | stm32-uart-001 |
| `handler_registered` | 1 | storage-013 |
| `explicit_memory_barrier` | 1 | threading-014 |
| `shared_flag_volatile` | 1 | threading-014 |
| `consumer_waits_for_flag` | 1 | threading-014 |
| `timer_period_less_than_wdt_timeout` | 1 | timer-007 |
| `two_channels_installed` | 1 | watchdog-004 |
| `separate_channel_ids` | 1 | watchdog-004 |
| `window_min_greater_than_zero` | 1 | watchdog-009 |
| `window_max_greater_than_zero` | 1 | watchdog-009 |
| `window_min_less_than_max` | 1 | watchdog-009 |

## TC Improvement Suggestions

