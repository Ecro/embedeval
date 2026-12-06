# EmbedEval Safe Guide for Embedded Engineers

*Auto-generated from benchmark results. Use this to decide when LLM-generated code needs human review.*

**Last updated:** 2026-12-06 13:15 UTC

## Models Tested

| Model | pass@1 | Cases |
|-------|--------|-------|
| claude-opus-5 | 70.0% | 267 |
| claude-sonnet-5 | 67.3% | 263 |
| claude-sonnet-5-5 | 72.7% | 267 |
| haiku | 57.1% | 233 |
| sonnet | 67.4% | 233 |
| mock | 0.0% | 8 |

## CRITICAL — Do Not Trust

*LLM fails >50% of the time. Always write this code manually or review every line.*

| Category | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|
| boot | 100% | 100% | 100% | 100% | 90% | 0% |
| dma | 54% | 38% | 38% | 8% | 31% | - |
| isr-concurrency | 31% | 38% | 38% | 38% | 23% | - |
| storage | 54% | 54% | 69% | 31% | 54% | - |
| memory-opt | 58% | 50% | 58% | 33% | 67% | - |
| threading | 40% | 53% | 53% | 33% | 33% | - |
| uart | 67% | 67% | 67% | 67% | 33% | - |
| security | 40% | 60% | 50% | 70% | 50% | - |
| ble | 73% | 73% | 73% | 45% | 82% | - |

## CAUTION — Always Review

*LLM fails 20-50%. Use as starting point only. Expert review mandatory.*

| Category | claude-opus-5 | claude-sonnet-5 | claude-sonnet-5-5 | haiku | sonnet | mock |
|----------|------|------|------|------|------|------|
| adc | 100% | 100% | 100% | 50% | 100% | - |
| timer | 75% | 83% | 83% | 50% | 83% | - |
| ota | 72% | 61% | 78% | 58% | 67% | - |
| yocto | 79% | 58% | 100% | 70% | 80% | - |
| networking | 65% | 59% | 71% | 75% | 75% | - |
| kconfig | 90% | 70% | 100% | 60% | 90% | - |
| watchdog | 80% | 80% | 60% | 60% | 90% | - |
| spi-i2c | 71% | 79% | 79% | 64% | 79% | - |
| gpio-basic | 83% | 83% | 83% | 83% | 67% | - |
| linux-driver | 78% | 69% | 67% | 70% | 70% | - |
| power-mgmt | 75% | 83% | 75% | 67% | 75% | - |
| sensor-driver | 83% | 67% | 83% | 67% | 75% | - |
| linux-userspace | 88% | 75% | 88% | - | - | - |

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
| `west_build_docker` | 48 | Review LLM output against hardware/RTOS requirements |
| `output_validation` | 42 | Review LLM output against hardware/RTOS requirements |
| `runtime_started` | 4 | Review LLM output against hardware/RTOS requirements |
| `window_min_greater_than_zero` | 3 | Review LLM output against hardware/RTOS requirements |
| `window_max_greater_than_zero` | 3 | Review LLM output against hardware/RTOS requirements |
| `window_min_less_than_max` | 3 | Review LLM output against hardware/RTOS requirements |
| `ext0_wakeup_level_low` | 3 | Review LLM output against hardware/RTOS requirements |
| `free_irq_before_cancel_work` | 3 | Review LLM output against hardware/RTOS requirements |
| `init_error_path_cleanup` | 3 | Init error paths must free all previously acquired resources |
| `dma_start_called_twice` | 3 | Review LLM output against hardware/RTOS requirements |
| `periodic_battery_check` | 3 | Review LLM output against hardware/RTOS requirements |
| `no_printk` | 3 | Review LLM output against hardware/RTOS requirements |
| `prescaler_arr_gives_1khz` | 3 | Review LLM output against hardware/RTOS requirements |
| `duty_cycle_approximately_50pct` | 3 | Review LLM output against hardware/RTOS requirements |
| `i2c_address_left_shifted` | 3 | Review LLM output against hardware/RTOS requirements |
| `receive_it_rearmed_in_callback` | 3 | Review LLM output against hardware/RTOS requirements |
| `is_err_guards_reset_control_get` | 3 | Review LLM output against hardware/RTOS requirements |
| `explicit_memory_barrier` | 3 | Data + index update needs compiler_barrier() or __dmb() |
| `shared_flag_volatile` | 3 | Variable shared with ISR/callback must be volatile |
| `consumer_waits_for_flag` | 3 | Review LLM output against hardware/RTOS requirements |

## Practical Recommendations

### When using LLM for embedded code:

1. **Always review** volatile qualifiers, memory barriers, and ISR-safe patterns
2. **Never trust** DMA configuration, memory domain setup, or lock ordering without verification
3. **Verify** error handling paths — LLMs often generate happy-path-only code
4. **Check** that Kconfig/prj.conf options match the APIs used in the code
5. **Test** on actual hardware or QEMU — static checks alone miss runtime issues

