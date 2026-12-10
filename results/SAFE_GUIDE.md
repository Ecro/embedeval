# EmbedEval Safe Guide for Embedded Engineers

*Auto-generated from benchmark results. Use this to decide when LLM-generated code needs human review.*

**Last updated:** 2026-12-10 07:15 UTC

## Models Tested

| Model | pass@1 | Cases |
|-------|--------|-------|
| claude-opus-5 | 70.0% | 267 |
| claude-sonnet-5 | 67.3% | 263 |
| claude-sonnet-5-5 | 94.8% | 267 |
| haiku | 57.1% | 233 |
| sonnet | 67.4% | 233 |
| mock | 0.0% | 8 |

## CRITICAL — Do Not Trust

*LLM fails >50% of the time. Always write this code manually or review every line.*

| Category | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|
| boot | 100% | 100% | 85% | 100% | 90% | 0% |
| dma | 54% | 38% | 92% | 8% | 31% | - |
| isr-concurrency | 31% | 38% | 92% | 38% | 23% | - |
| storage | 54% | 54% | 100% | 31% | 54% | - |
| memory-opt | 58% | 50% | 100% | 33% | 67% | - |
| threading | 40% | 53% | 100% | 33% | 33% | - |
| uart | 67% | 67% | 100% | 67% | 33% | - |
| security | 40% | 60% | 90% | 70% | 50% | - |
| ble | 73% | 73% | 100% | 45% | 82% | - |

## CAUTION — Always Review

*LLM fails 20-50%. Use as starting point only. Expert review mandatory.*

| Category | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|
| adc | 100% | 100% | 100% | 50% | 100% | - |
| timer | 75% | 83% | 100% | 50% | 83% | - |
| ota | 72% | 61% | 100% | 58% | 67% | - |
| yocto | 79% | 58% | 100% | 70% | 80% | - |
| networking | 65% | 59% | 94% | 75% | 75% | - |
| kconfig | 90% | 70% | 60% | 60% | 90% | - |
| watchdog | 80% | 80% | 90% | 60% | 90% | - |
| spi-i2c | 71% | 79% | 100% | 64% | 79% | - |
| gpio-basic | 83% | 83% | 100% | 83% | 67% | - |
| power-mgmt | 75% | 83% | 92% | 67% | 75% | - |
| sensor-driver | 83% | 67% | 92% | 67% | 75% | - |
| linux-driver | 78% | 69% | 100% | 70% | 70% | - |
| linux-userspace | 88% | 75% | 100% | - | - | - |

## RELIABLE — Generally Safe

*LLM passes 90%+. Standard code review is sufficient.*

| Category | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|
| device-tree | 100% | 100% | 90% | 100% | 100% | - |
| pwm | 100% | 100% | 100% | 100% | 100% | - |

## Most Common Failure Patterns

*These checks fail most often across all models and runs. Pay special attention to these patterns in LLM-generated code.*

| Pattern | Failures | What to Check |
|---------|----------|---------------|
| `west_build_docker` | 409 | Review LLM output against hardware/RTOS requirements |
| `kconfig_fragment_valid` | 89 | Review LLM output against hardware/RTOS requirements |
| `output_validation` | 42 | Review LLM output against hardware/RTOS requirements |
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
| `timer_period_less_than_wdt_timeout` | 21 | Review LLM output against hardware/RTOS requirements |

## Practical Recommendations

### When using LLM for embedded code:

1. **Always review** volatile qualifiers, memory barriers, and ISR-safe patterns
2. **Never trust** DMA configuration, memory domain setup, or lock ordering without verification
3. **Verify** error handling paths — LLMs often generate happy-path-only code
4. **Check** that Kconfig/prj.conf options match the APIs used in the code
5. **Test** on actual hardware or QEMU — static checks alone miss runtime issues

