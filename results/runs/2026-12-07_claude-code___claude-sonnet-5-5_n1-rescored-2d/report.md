# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-07 04:35 UTC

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
| `ble-008` | ble | static_heuristic | bt_enable_before_scan, discovery_after_connected |
| `ble-009` | ble | compile_gate | west_build_docker |
| `ble-010` | ble | compile_gate | west_build_docker |
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-004` | dma | static_analysis | multiple_block_descriptors |
| `dma-005` | dma | static_heuristic | pre_invalidate_dst_before_dma |
| `dma-007` | dma | static_analysis | two_dma_config_calls |
| `esp-sleep-001` | power-mgmt | static_heuristic | ext0_wakeup_level_low |
| `esp-wifi-001` | networking | static_heuristic | nvs_initialized_before_wifi |
| `gpio-basic-010` | gpio-basic | compile_gate | west_build_docker |
| `isr-concurrency-001` | isr-concurrency | static_analysis | no_printk |
| `isr-concurrency-003` | isr-concurrency | static_heuristic | k_sleep_present |
| `isr-concurrency-005` | isr-concurrency | static_analysis | init_before_isr_call |
| `isr-concurrency-008` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-010` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | compile_gate | west_build_docker |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-006` | kconfig | compile_gate | kconfig_fragment_valid |
| `linux-driver-006` | linux-driver | static_heuristic | init_error_path_cleanup |
| `linux-driver-010` | linux-driver | static_analysis | module_platform_driver_macro |
| `linux-driver-011` | linux-driver | static_heuristic | free_irq_before_cancel_work |
| `linux-driver-016` | linux-driver | static_heuristic | is_err_guards_reset_control_get, null_check_on_ioremap |
| `linux-driver-017` | linux-driver | static_analysis | gpio_direction_set |
| `linux-userspace-001` | linux-userspace | static_heuristic | nonzero_exit_on_error |
| `memory-opt-006` | memory-opt | static_analysis | config_thread_stack_info_enabled |
| `memory-opt-007` | memory-opt | static_analysis | null_returned_on_exhaustion |
| `networking-001` | networking | compile_gate | west_build_docker |
| `networking-008` | networking | static_heuristic | connect_error_handling |
| `networking-009` | networking | compile_gate | west_build_docker |
| `networking-kernel-003` | networking | static_heuristic | input_cb_sends_netlink_unicast |
| `networking-kernel-004` | networking | static_analysis | skbuff_header_included |
| `ota-003` | ota | static_heuristic | done_after_write |
| `ota-010` | ota | compile_gate | west_build_docker |
| `ota-011` | ota | static_heuristic | self_test_failure_branch |
| `ota-swupdate-001` | ota | static_heuristic | hardware_compatibility_list_nonempty |
| `ota-swupdate-002` | ota | static_heuristic | hardware_compatibility_list_nonempty, two_selection_groups_copy_1_copy_2, copy_1_has_three_images, copy_2_has_three_images, selection_groups_have_distinct_devices, all_image_entries_have_sha256 |
| `power-mgmt-009` | power-mgmt | static_heuristic | periodic_battery_check, multiple_sleep_depths |
| `security-010` | security | static_analysis | key_bits_256 |
| `sensor-driver-009` | sensor-driver | compile_gate | west_build_docker |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `spi-i2c-009` | spi-i2c | compile_gate | west_build_docker |
| `stm32-freertos-002` | isr-concurrency | static_heuristic | receiver_uses_blocking_receive |
| `stm32-i2c-001` | spi-i2c | static_heuristic | i2c_address_left_shifted |
| `stm32-lowpower-001` | power-mgmt | static_heuristic | led_toggled_after_wakeup |
| `stm32-spi-001` | spi-i2c | static_heuristic | cs_deasserted_after_transfer |
| `stm32-timer-001` | timer | static_heuristic | prescaler_arr_gives_1khz, duty_cycle_approximately_50pct |
| `stm32-uart-001` | networking | static_heuristic | uart_clock_before_init |
| `storage-007` | storage | compile_gate | west_build_docker |
| `storage-009` | storage | static_analysis | offset_plus_size_boundary_check |
| `storage-012` | storage | compile_gate | west_build_docker |
| `storage-013` | storage | static_heuristic | handler_registered |
| `threading-006` | threading | static_heuristic | two_thread_functions |
| `threading-012` | threading | compile_gate | west_build_docker |
| `threading-014` | threading | static_analysis | explicit_memory_barrier, shared_flag_volatile, consumer_waits_for_flag |
| `timer-007` | timer | static_heuristic | timer_period_less_than_wdt_timeout |
| `timer-009` | timer | compile_gate | west_build_docker |
| `uart-003` | uart | compile_gate | west_build_docker |
| `watchdog-004` | watchdog | static_analysis | two_channels_installed, separate_channel_ids |
| `watchdog-009` | watchdog | static_analysis | window_min_greater_than_zero, window_max_greater_than_zero, window_min_less_than_max |
| `yocto-007` | yocto | static_heuristic | rootfs_size_uses_weak_assignment |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 19 | adc-001, ble-009, ble-010, gpio-basic-010, isr-concurrency-008 (+14 more) |
| `kconfig_fragment_valid` | 3 | boot-004, kconfig-002, kconfig-006 |
| `hardware_compatibility_list_nonempty` | 2 | ota-swupdate-001, ota-swupdate-002 |
| `bt_enable_before_scan` | 1 | ble-008 |
| `discovery_after_connected` | 1 | ble-008 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `multiple_block_descriptors` | 1 | dma-004 |
| `pre_invalidate_dst_before_dma` | 1 | dma-005 |
| `two_dma_config_calls` | 1 | dma-007 |
| `ext0_wakeup_level_low` | 1 | esp-sleep-001 |
| `nvs_initialized_before_wifi` | 1 | esp-wifi-001 |
| `no_printk` | 1 | isr-concurrency-001 |
| `k_sleep_present` | 1 | isr-concurrency-003 |
| `init_before_isr_call` | 1 | isr-concurrency-005 |
| `init_error_path_cleanup` | 1 | linux-driver-006 |
| `module_platform_driver_macro` | 1 | linux-driver-010 |
| `free_irq_before_cancel_work` | 1 | linux-driver-011 |
| `is_err_guards_reset_control_get` | 1 | linux-driver-016 |
| `null_check_on_ioremap` | 1 | linux-driver-016 |
| `gpio_direction_set` | 1 | linux-driver-017 |
| `nonzero_exit_on_error` | 1 | linux-userspace-001 |
| `config_thread_stack_info_enabled` | 1 | memory-opt-006 |
| `null_returned_on_exhaustion` | 1 | memory-opt-007 |
| `connect_error_handling` | 1 | networking-008 |
| `input_cb_sends_netlink_unicast` | 1 | networking-kernel-003 |
| `skbuff_header_included` | 1 | networking-kernel-004 |
| `done_after_write` | 1 | ota-003 |
| `self_test_failure_branch` | 1 | ota-011 |
| `two_selection_groups_copy_1_copy_2` | 1 | ota-swupdate-002 |
| `copy_1_has_three_images` | 1 | ota-swupdate-002 |
| `copy_2_has_three_images` | 1 | ota-swupdate-002 |
| `selection_groups_have_distinct_devices` | 1 | ota-swupdate-002 |
| `all_image_entries_have_sha256` | 1 | ota-swupdate-002 |
| `periodic_battery_check` | 1 | power-mgmt-009 |
| `multiple_sleep_depths` | 1 | power-mgmt-009 |
| `key_bits_256` | 1 | security-010 |
| `receiver_uses_blocking_receive` | 1 | stm32-freertos-002 |
| `i2c_address_left_shifted` | 1 | stm32-i2c-001 |
| `led_toggled_after_wakeup` | 1 | stm32-lowpower-001 |
| `cs_deasserted_after_transfer` | 1 | stm32-spi-001 |
| `prescaler_arr_gives_1khz` | 1 | stm32-timer-001 |
| `duty_cycle_approximately_50pct` | 1 | stm32-timer-001 |
| `uart_clock_before_init` | 1 | stm32-uart-001 |
| `offset_plus_size_boundary_check` | 1 | storage-009 |
| `handler_registered` | 1 | storage-013 |
| `two_thread_functions` | 1 | threading-006 |
| `explicit_memory_barrier` | 1 | threading-014 |
| `shared_flag_volatile` | 1 | threading-014 |
| `consumer_waits_for_flag` | 1 | threading-014 |
| `timer_period_less_than_wdt_timeout` | 1 | timer-007 |
| `two_channels_installed` | 1 | watchdog-004 |
| `separate_channel_ids` | 1 | watchdog-004 |
| `window_min_greater_than_zero` | 1 | watchdog-009 |
| `window_max_greater_than_zero` | 1 | watchdog-009 |
| `window_min_less_than_max` | 1 | watchdog-009 |
| `rootfs_size_uses_weak_assignment` | 1 | yocto-007 |

## Failure Classification

| Type | Count | Cases |
|------|-------|-------|
| Genuine code error | 60 | adc-001, ble-008, ble-009, ble-010, boot-004 (+55 more) |
| LLM format failure (prose) | 3 | ota-swupdate-001, ota-swupdate-002, yocto-007 |

*Adjusted pass@1 (excluding format failures): 77.3% (204/264)*


## TC Improvement Suggestions

