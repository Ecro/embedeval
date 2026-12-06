# Benchmark Report: claude-code://claude-sonnet-5-5

**Date:** 2026-12-06 11:58 UTC

## Summary

| Metric | Value |
|--------|-------|
| Model | claude-code://claude-sonnet-5-5 |
| Total Cases | 267 |
| Passed | 191 |
| Failed | 76 |
| pass@1 | 71.5% |

## Failed Cases (76)

| Case | Difficulty | Failed Layer | Failed Checks |
|------|-----------|-------------|--------------|
| `ble-008` | ble | static_heuristic | bt_enable_before_scan, conn_unref_in_disconnected |
| `ble-009` | ble | compile_gate | west_build_docker |
| `ble-010` | ble | compile_gate | west_build_docker |
| `dma-002` | dma | runtime_execution | runtime_started |
| `dma-003` | dma | static_heuristic | reload_in_callback |
| `dma-004` | dma | static_analysis | multiple_block_descriptors |
| `dma-007` | dma | static_analysis | two_dma_config_calls |
| `dma-009` | dma | static_heuristic | dma_start_called_twice |
| `dma-010` | dma | runtime_execution | runtime_started |
| `dma-012` | dma | static_analysis | buffer_alignment |
| `esp-ble-001` | ble | static_analysis | ble_header, esp_bluedroid_init_called, gatts_app_register_called, no_nimble_apis |
| `esp-i2c-001` | spi-i2c | static_analysis | i2c_master_header, i2c_master_new_api, no_legacy_i2c_driver |
| `esp-sleep-001` | power-mgmt | static_heuristic | ext0_wakeup_level_low |
| `gpio-basic-010` | gpio-basic | compile_gate | west_build_docker |
| `isr-concurrency-001` | isr-concurrency | static_analysis | no_printk |
| `isr-concurrency-002` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-003` | isr-concurrency | static_heuristic | k_sleep_present |
| `isr-concurrency-005` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-006` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-008` | isr-concurrency | runtime_execution | output_validation |
| `isr-concurrency-009` | isr-concurrency | compile_gate | west_build_docker |
| `isr-concurrency-011` | isr-concurrency | runtime_execution | output_validation |
| `kconfig-001` | kconfig | static_analysis | spi_dma_enabled |
| `kconfig-010` | kconfig | static_analysis | hw_cc3xx_enabled |
| `linux-driver-006` | linux-driver | static_heuristic | init_error_path_cleanup |
| `linux-driver-011` | linux-driver | static_heuristic | free_irq_before_cancel_work |
| `linux-driver-013` | linux-driver | static_analysis | mod_devicetable_header_included |
| `linux-driver-016` | linux-driver | static_heuristic | is_err_guards_reset_control_get |
| `memory-opt-001` | memory-opt | runtime_execution | output_validation |
| `memory-opt-003` | memory-opt | runtime_execution | output_validation |
| `memory-opt-006` | memory-opt | static_analysis | config_thread_stack_info_enabled |
| `memory-opt-012` | memory-opt | runtime_execution | output_validation |
| `networking-001` | networking | compile_gate | west_build_docker |
| `networking-005` | networking | static_heuristic | request_timeout_set |
| `networking-006` | networking | compile_gate | west_build_docker |
| `networking-009` | networking | compile_gate | west_build_docker |
| `networking-kernel-003` | networking | static_heuristic | input_cb_sends_netlink_unicast |
| `networking-kernel-004` | networking | static_heuristic | genl_family_has_policy_array |
| `ota-010` | ota | compile_gate | west_build_docker |
| `power-mgmt-005` | power-mgmt | static_heuristic | all_three_devices_suspended |
| `power-mgmt-009` | power-mgmt | static_heuristic | periodic_battery_check |
| `power-mgmt-010` | power-mgmt | static_heuristic | state_get_return_checked |
| `security-001` | security | runtime_execution | output_validation |
| `security-004` | security | runtime_execution | output_validation |
| `security-007` | security | static_heuristic | error_path_returns_early |
| `security-008` | security | runtime_execution | output_validation |
| `sensor-driver-009` | sensor-driver | compile_gate | west_build_docker |
| `sensor-driver-010` | sensor-driver | compile_gate | west_build_docker |
| `spi-i2c-006` | spi-i2c | static_heuristic | no_k_forever_timeout |
| `spi-i2c-009` | spi-i2c | compile_gate | west_build_docker |
| `stm32-i2c-001` | spi-i2c | static_heuristic | i2c_address_left_shifted |
| `stm32-spi-001` | spi-i2c | static_heuristic | cs_deasserted_after_transfer |
| `stm32-timer-001` | timer | static_heuristic | prescaler_arr_gives_1khz, duty_cycle_approximately_50pct |
| `stm32-uart-001` | networking | static_heuristic | receive_it_rearmed_in_callback |
| `storage-002` | storage | runtime_execution | output_validation |
| `storage-005` | storage | compile_gate | west_build_docker |
| `storage-009` | storage | compile_gate | west_build_docker |
| `storage-013` | storage | static_heuristic | handler_registered |
| `threading-001` | threading | static_heuristic | different_thread_priorities, queue_capacity_positive |
| `threading-004` | threading | static_heuristic | mutex_holder_sleeps_while_locked |
| `threading-006` | threading | static_heuristic | two_thread_functions |
| `threading-007` | threading | static_heuristic | volatile_on_initialized_flag |
| `threading-010` | threading | static_analysis | k_sem_for_write_exclusion |
| `threading-011` | threading | runtime_execution | output_validation |
| `threading-012` | threading | compile_gate | west_build_docker |
| `threading-013` | threading | runtime_execution | output_validation |
| `threading-014` | threading | static_analysis | explicit_memory_barrier, shared_flag_volatile, consumer_waits_for_flag |
| `timer-004` | timer | static_heuristic | main_waits_for_work |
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
| `west_build_docker` | 17 | isr-concurrency-006, networking-001, networking-006, storage-005, threading-012 (+12 more) |
| `output_validation` | 13 | isr-concurrency-002, isr-concurrency-005, isr-concurrency-008, isr-concurrency-011, memory-opt-001 (+8 more) |
| `runtime_started` | 2 | dma-002, dma-010 |
| `init_error_path_cleanup` | 1 | linux-driver-006 |
| `free_irq_before_cancel_work` | 1 | linux-driver-011 |
| `mod_devicetable_header_included` | 1 | linux-driver-013 |
| `is_err_guards_reset_control_get` | 1 | linux-driver-016 |
| `input_cb_sends_netlink_unicast` | 1 | networking-kernel-003 |
| `genl_family_has_policy_array` | 1 | networking-kernel-004 |
| `ssl_autoconf_flags_correct` | 1 | yocto-012 |
| `i2c_master_header` | 1 | esp-i2c-001 |
| `i2c_master_new_api` | 1 | esp-i2c-001 |
| `no_legacy_i2c_driver` | 1 | esp-i2c-001 |
| `i2c_address_left_shifted` | 1 | stm32-i2c-001 |
| `cs_deasserted_after_transfer` | 1 | stm32-spi-001 |
| `receive_it_rearmed_in_callback` | 1 | stm32-uart-001 |
| `bt_enable_before_scan` | 1 | ble-008 |
| `conn_unref_in_disconnected` | 1 | ble-008 |
| `reload_in_callback` | 1 | dma-003 |
| `multiple_block_descriptors` | 1 | dma-004 |
| `two_dma_config_calls` | 1 | dma-007 |
| `dma_start_called_twice` | 1 | dma-009 |
| `buffer_alignment` | 1 | dma-012 |
| `no_printk` | 1 | isr-concurrency-001 |
| `k_sleep_present` | 1 | isr-concurrency-003 |
| `spi_dma_enabled` | 1 | kconfig-001 |
| `config_thread_stack_info_enabled` | 1 | memory-opt-006 |
| `request_timeout_set` | 1 | networking-005 |
| `all_three_devices_suspended` | 1 | power-mgmt-005 |
| `error_path_returns_early` | 1 | security-007 |
| `no_k_forever_timeout` | 1 | spi-i2c-006 |
| `handler_registered` | 1 | storage-013 |
| `different_thread_priorities` | 1 | threading-001 |
| `queue_capacity_positive` | 1 | threading-001 |
| `mutex_holder_sleeps_while_locked` | 1 | threading-004 |
| `two_thread_functions` | 1 | threading-006 |
| `volatile_on_initialized_flag` | 1 | threading-007 |
| `explicit_memory_barrier` | 1 | threading-014 |
| `shared_flag_volatile` | 1 | threading-014 |
| `consumer_waits_for_flag` | 1 | threading-014 |
| `main_waits_for_work` | 1 | timer-004 |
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
| `hw_cc3xx_enabled` | 1 | kconfig-010 |
| `periodic_battery_check` | 1 | power-mgmt-009 |
| `state_get_return_checked` | 1 | power-mgmt-010 |
| `k_sem_for_write_exclusion` | 1 | threading-010 |
| `window_min_greater_than_zero` | 1 | watchdog-009 |
| `window_max_greater_than_zero` | 1 | watchdog-009 |
| `window_min_less_than_max` | 1 | watchdog-009 |

## TC Improvement Suggestions

