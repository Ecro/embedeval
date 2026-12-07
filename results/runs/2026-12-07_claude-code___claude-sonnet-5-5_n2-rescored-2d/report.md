# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-07 05:15 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 197 |
| Failed | 70 |
| pass@1 | 73.8% |

## Failed Cases (70)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `adc-001` | adc | compile_gate | west_build_docker |
| `ble-008` | ble | static_heuristic | bt_enable_before_scan, conn_unref_in_disconnected |
| `ble-009` | ble | compile_gate | west_build_docker |
| `ble-010` | ble | compile_gate | west_build_docker |
| `boot-004` | boot | compile_gate | kconfig_fragment_valid |
| `boot-008` | boot | compile_gate | kconfig_fragment_valid |
| `device-tree-007` | device-tree | compile_gate | devicetree_overlay_valid |
| `dma-003` | dma | static_heuristic | reload_in_callback |
| `dma-004` | dma | static_analysis | multiple_block_descriptors |
| `dma-007` | dma | static_analysis | two_dma_config_calls |
| `dma-010` | dma | runtime_execution | runtime_started |
| `esp-spi-001` | spi-i2c | static_heuristic | spi_device_transmit_error_checked |
| `gpio-basic-010` | gpio-basic | compile_gate | west_build_docker |
| `isr-concurrency-001` | isr-concurrency | static_analysis | no_printk |
| `isr-concurrency-002` | isr-concurrency | static_heuristic | no_forbidden_apis_in_isr |
| `isr-concurrency-003` | isr-concurrency | static_heuristic | k_sleep_present |
| `isr-concurrency-005` | isr-concurrency | static_heuristic | isr_submits_work, work_handler_does_processing, atomic_counter_in_isr, k_sleep_for_drain |
| `isr-concurrency-006` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-008` | isr-concurrency | static_heuristic | memory_barrier_present, barrier_between_data_and_index_update |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | static_heuristic | isr_signals_via_semaphore |
| `kconfig-002` | kconfig | compile_gate | kconfig_fragment_valid |
| `kconfig-005` | kconfig | compile_gate | kconfig_fragment_valid |
| `linux-driver-006` | linux-driver | static_heuristic | init_error_path_cleanup |
| `linux-driver-010` | linux-driver | static_analysis | module_platform_driver_macro |
| `linux-driver-015` | linux-driver | static_heuristic | regmap_write_used, regmap_read_used |
| `linux-driver-016` | linux-driver | static_heuristic | is_err_guards_reset_control_get, null_check_on_ioremap |
| `linux-driver-017` | linux-driver | static_analysis | gpio_direction_set |
| `linux-userspace-001` | linux-userspace | static_heuristic | nonzero_exit_on_error |
| `memory-opt-006` | memory-opt | static_analysis | config_thread_stack_info_enabled |
| `networking-001` | networking | compile_gate | west_build_docker |
| `networking-005` | networking | static_heuristic | request_timeout_set |
| `networking-006` | networking | compile_gate | west_build_docker |
| `networking-009` | networking | compile_gate | west_build_docker |
| `networking-kernel-003` | networking | static_heuristic | input_cb_sends_netlink_unicast |
| `networking-kernel-004` | networking | static_analysis | skbuff_header_included |
| `ota-010` | ota | compile_gate | west_build_docker |
| `ota-swupdate-001` | ota | static_heuristic | hardware_compatibility_list_nonempty |
| `ota-swupdate-002` | ota | static_heuristic | two_selection_groups_copy_1_copy_2, copy_1_has_three_images, copy_2_has_three_images, selection_groups_have_distinct_devices, all_image_entries_have_sha256 |
| `ota-swupdate-003` | ota | static_heuristic | hardware_compatibility_present |
| `ota-swupdate-004` | ota | static_heuristic | hardware_compatibility_list_nonempty |
| `power-mgmt-005` | power-mgmt | static_heuristic | all_three_devices_suspended |
| `power-mgmt-009` | power-mgmt | static_heuristic | periodic_battery_check |
| `power-mgmt-010` | power-mgmt | static_heuristic | state_get_return_checked |
| `sensor-driver-009` | sensor-driver | compile_gate | west_build_docker |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `spi-i2c-006` | spi-i2c | static_heuristic | no_k_forever_timeout |
| `spi-i2c-009` | spi-i2c | compile_gate | west_build_docker |
| `stm32-dma-001` | dma | static_heuristic | dma_buffers_not_on_stack |
| `stm32-i2c-001` | spi-i2c | static_heuristic | i2c_address_left_shifted |
| `stm32-lowpower-001` | power-mgmt | static_heuristic | led_toggled_after_wakeup |
| `stm32-spi-001` | spi-i2c | static_heuristic | cs_deasserted_after_transfer, spi_clock_before_init |
| `stm32-timer-001` | timer | static_heuristic | prescaler_arr_gives_1khz, duty_cycle_approximately_50pct, timer_clock_before_init |
| `stm32-uart-001` | networking | static_heuristic | receive_it_rearmed_in_callback, uart_clock_before_init |
| `storage-003` | storage | compile_gate | west_build_docker |
| `storage-005` | storage | compile_gate | west_build_docker |
| `storage-009` | storage | compile_gate | west_build_docker |
| `storage-013` | storage | static_heuristic | handler_registered |
| `threading-006` | threading | static_heuristic | two_thread_functions |
| `threading-010` | threading | static_analysis | k_sem_for_write_exclusion |
| `threading-011` | threading | static_heuristic | high_priority_thread |
| `threading-012` | threading | compile_gate | west_build_docker |
| `threading-014` | threading | static_analysis | explicit_memory_barrier, shared_flag_volatile, consumer_waits_for_flag |
| `timer-004` | timer | static_heuristic | main_waits_for_work |
| `timer-007` | timer | static_heuristic | timer_period_less_than_wdt_timeout |
| `timer-009` | timer | compile_gate | west_build_docker |
| `uart-003` | uart | compile_gate | west_build_docker |
| `watchdog-004` | watchdog | static_analysis | two_channels_installed, separate_channel_ids |
| `watchdog-009` | watchdog | static_analysis | window_min_greater_than_zero, window_max_greater_than_zero, window_min_less_than_max |
| `yocto-007` | yocto | static_heuristic | rootfs_size_uses_weak_assignment |

## Failure Patterns

| Check Name | Failures | Cases |
|-----------|----------|-------|
| `west_build_docker` | 19 | adc-001, ble-009, ble-010, gpio-basic-010, isr-concurrency-006 (+14 more) |
| `kconfig_fragment_valid` | 4 | boot-004, boot-008, kconfig-002, kconfig-005 |
| `hardware_compatibility_list_nonempty` | 2 | ota-swupdate-001, ota-swupdate-004 |
| `bt_enable_before_scan` | 1 | ble-008 |
| `conn_unref_in_disconnected` | 1 | ble-008 |
| `devicetree_overlay_valid` | 1 | device-tree-007 |
| `reload_in_callback` | 1 | dma-003 |
| `multiple_block_descriptors` | 1 | dma-004 |
| `two_dma_config_calls` | 1 | dma-007 |
| `runtime_started` | 1 | dma-010 |
| `spi_device_transmit_error_checked` | 1 | esp-spi-001 |
| `no_printk` | 1 | isr-concurrency-001 |
| `no_forbidden_apis_in_isr` | 1 | isr-concurrency-002 |
| `k_sleep_present` | 1 | isr-concurrency-003 |
| `isr_submits_work` | 1 | isr-concurrency-005 |
| `work_handler_does_processing` | 1 | isr-concurrency-005 |
| `atomic_counter_in_isr` | 1 | isr-concurrency-005 |
| `k_sleep_for_drain` | 1 | isr-concurrency-005 |
| `memory_barrier_present` | 1 | isr-concurrency-008 |
| `barrier_between_data_and_index_update` | 1 | isr-concurrency-008 |
| `isr_signals_via_semaphore` | 1 | isr-concurrency-011 |
| `init_error_path_cleanup` | 1 | linux-driver-006 |
| `module_platform_driver_macro` | 1 | linux-driver-010 |
| `regmap_write_used` | 1 | linux-driver-015 |
| `regmap_read_used` | 1 | linux-driver-015 |
| `is_err_guards_reset_control_get` | 1 | linux-driver-016 |
| `null_check_on_ioremap` | 1 | linux-driver-016 |
| `gpio_direction_set` | 1 | linux-driver-017 |
| `nonzero_exit_on_error` | 1 | linux-userspace-001 |
| `config_thread_stack_info_enabled` | 1 | memory-opt-006 |
| `request_timeout_set` | 1 | networking-005 |
| `input_cb_sends_netlink_unicast` | 1 | networking-kernel-003 |
| `skbuff_header_included` | 1 | networking-kernel-004 |
| `two_selection_groups_copy_1_copy_2` | 1 | ota-swupdate-002 |
| `copy_1_has_three_images` | 1 | ota-swupdate-002 |
| `copy_2_has_three_images` | 1 | ota-swupdate-002 |
| `selection_groups_have_distinct_devices` | 1 | ota-swupdate-002 |
| `all_image_entries_have_sha256` | 1 | ota-swupdate-002 |
| `hardware_compatibility_present` | 1 | ota-swupdate-003 |
| `all_three_devices_suspended` | 1 | power-mgmt-005 |
| `periodic_battery_check` | 1 | power-mgmt-009 |
| `state_get_return_checked` | 1 | power-mgmt-010 |
| `no_k_forever_timeout` | 1 | spi-i2c-006 |
| `dma_buffers_not_on_stack` | 1 | stm32-dma-001 |
| `i2c_address_left_shifted` | 1 | stm32-i2c-001 |
| `led_toggled_after_wakeup` | 1 | stm32-lowpower-001 |
| `cs_deasserted_after_transfer` | 1 | stm32-spi-001 |
| `spi_clock_before_init` | 1 | stm32-spi-001 |
| `prescaler_arr_gives_1khz` | 1 | stm32-timer-001 |
| `duty_cycle_approximately_50pct` | 1 | stm32-timer-001 |
| `timer_clock_before_init` | 1 | stm32-timer-001 |
| `receive_it_rearmed_in_callback` | 1 | stm32-uart-001 |
| `uart_clock_before_init` | 1 | stm32-uart-001 |
| `handler_registered` | 1 | storage-013 |
| `two_thread_functions` | 1 | threading-006 |
| `k_sem_for_write_exclusion` | 1 | threading-010 |
| `high_priority_thread` | 1 | threading-011 |
| `explicit_memory_barrier` | 1 | threading-014 |
| `shared_flag_volatile` | 1 | threading-014 |
| `consumer_waits_for_flag` | 1 | threading-014 |
| `main_waits_for_work` | 1 | timer-004 |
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
| Genuine code error | 65 | adc-001, ble-008, ble-009, ble-010, boot-004 (+60 more) |
| LLM format failure (prose) | 5 | ota-swupdate-001, ota-swupdate-002, ota-swupdate-003, ota-swupdate-004, yocto-007 |

*Adjusted pass@1 (excluding format failures): 75.2% (197/262)*


## TC Improvement Suggestions

