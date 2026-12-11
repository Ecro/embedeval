# EmbedEval Safe Guide for Embedded Engineers

*Auto-generated from benchmark results. Use this to decide when LLM-generated code needs human review.*

**Last updated:** 2026-12-11 10:04 UTC

## Models Tested

| Model | pass@1 | Cases |
|-------|--------|-------|
| claude-haiku-5-5 | 87.1% | 309 |
| claude-opus-5 | 70.0% | 267 |
| claude-sonnet-5 | 67.3% | 263 |
| claude-sonnet-5-5 | 97.4% | 309 |
| haiku | 57.1% | 233 |
| sonnet | 67.4% | 233 |
| mock | 0.0% | 8 |

## CRITICAL — Do Not Trust

*LLM fails >50% of the time. Always write this code manually or review every line.*

| Category | claude-haiku-5-5 | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|------|
| boot | 69% | 100% | 100% | 85% | 100% | 90% | 0% |
| dma | 50% | 54% | 38% | 93% | 8% | 31% | - |
| isr-concurrency | 100% | 31% | 38% | 100% | 38% | 23% | - |
| can-bus | 25% | - | - | 75% | - | - | - |
| storage | 86% | 54% | 54% | 93% | 31% | 54% | - |
| memory-opt | 77% | 58% | 50% | 100% | 33% | 67% | - |
| threading | 94% | 40% | 53% | 100% | 33% | 33% | - |
| uart | 100% | 67% | 67% | 100% | 67% | 33% | - |
| security | 100% | 40% | 60% | 100% | 70% | 50% | - |
| ble | 82% | 73% | 73% | 100% | 45% | 82% | - |

## CAUTION — Always Review

*LLM fails 20-50%. Use as starting point only. Expert review mandatory.*

| Category | claude-haiku-5-5 | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|------|
| adc | 100% | 100% | 100% | 100% | 50% | 100% | - |
| kconfig | 50% | 90% | 70% | 90% | 60% | 90% | - |
| modbus | 50% | - | - | 100% | - | - | - |
| timer | 100% | 75% | 83% | 100% | 50% | 83% | - |
| ota | 94% | 72% | 61% | 100% | 58% | 67% | - |
| yocto | 100% | 79% | 58% | 100% | 70% | 80% | - |
| networking | 100% | 65% | 59% | 100% | 75% | 75% | - |
| device-tree | 60% | 100% | 100% | 90% | 100% | 100% | - |
| watchdog | 100% | 80% | 80% | 100% | 60% | 90% | - |
| power-mgmt | 62% | 75% | 83% | 92% | 67% | 75% | - |
| spi-i2c | 100% | 71% | 79% | 100% | 64% | 79% | - |
| gpio-basic | 100% | 83% | 83% | 100% | 83% | 67% | - |
| sensor-driver | 100% | 83% | 67% | 100% | 67% | 75% | - |
| linux-driver | 94% | 78% | 69% | 100% | 70% | 70% | - |
| linux-userspace | 100% | 88% | 75% | 100% | - | - | - |

## RELIABLE — Generally Safe

*LLM passes 90%+. Standard code review is sufficient.*

| Category | claude-haiku-5-5 | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|------|
| control-dsp | 100% | - | - | 100% | - | - | - |
| fault-diagnosis | 100% | - | - | 100% | - | - | - |
| pwm | 100% | 100% | 100% | 100% | 100% | 100% | - |
| register-driver | 100% | - | - | 100% | - | - | - |

## Most Common Failure Patterns

*These checks fail most often across all models and runs. Pay special attention to these patterns in LLM-generated code.*

| Pattern | Failures | What to Check |
|---------|----------|---------------|
| `west_build_docker` | 502 | Review LLM output against hardware/RTOS requirements |
| `kconfig_fragment_valid` | 140 | Review LLM output against hardware/RTOS requirements |
| `output_validation` | 43 | Review LLM output against hardware/RTOS requirements |
| `devicetree_overlay_valid` | 38 | Review LLM output against hardware/RTOS requirements |
| `window_min_greater_than_zero` | 21 | Review LLM output against hardware/RTOS requirements |
| `window_max_greater_than_zero` | 21 | Review LLM output against hardware/RTOS requirements |
| `window_min_less_than_max` | 21 | Review LLM output against hardware/RTOS requirements |
| `init_error_path_cleanup` | 21 | Init error paths must free all previously acquired resources |
| `periodic_battery_check` | 21 | Review LLM output against hardware/RTOS requirements |
| `prescaler_arr_gives_1khz` | 21 | Review LLM output against hardware/RTOS requirements |
| `duty_cycle_approximately_50pct` | 21 | Review LLM output against hardware/RTOS requirements |
| `i2c_address_left_shifted` | 21 | Review LLM output against hardware/RTOS requirements |
| `is_err_guards_reset_control_get` | 21 | Review LLM output against hardware/RTOS requirements |
| `explicit_memory_barrier` | 21 | Data + index update needs compiler_barrier() or __dmb() |
| `shared_flag_volatile` | 21 | Variable shared with ISR/callback must be volatile |
| `consumer_waits_for_flag` | 21 | Review LLM output against hardware/RTOS requirements |
| `handler_registered` | 21 | Review LLM output against hardware/RTOS requirements |
| `k_sleep_present` | 21 | Review LLM output against hardware/RTOS requirements |
| `multiple_block_descriptors` | 21 | Review LLM output against hardware/RTOS requirements |
| `input_cb_sends_netlink_unicast` | 21 | Review LLM output against hardware/RTOS requirements |

## Practical Recommendations

### When using LLM for embedded code:

1. **Always review** volatile qualifiers, memory barriers, and ISR-safe patterns
2. **Never trust** DMA configuration, memory domain setup, or lock ordering without verification
3. **Verify** error handling paths — LLMs often generate happy-path-only code
4. **Check** that Kconfig/prj.conf options match the APIs used in the code
5. **Test** on actual hardware or QEMU — static checks alone miss runtime issues

