Implement an integer exponential moving average (first-order IIR low-pass) in C for a Zephyr RTOS 4.1 application that smooths an ADC stream on a microcontroller without an FPU. Samples are signed 16-bit (`int16_t`): a bipolar 16-bit ADC, so the whole range -32768 .. 32767 occurs, including full-scale jumps from one end to the other.

The smoothing factor is `alpha = 1 / 2^shift` with an integer `shift` from 0 to 15. Provide one statically allocated filter behind exactly these functions (they must not be `static`: the grader's tests call them):

```c
int ema_init(unsigned int shift);
void ema_reset(void);
int16_t ema_update(int16_t sample);
```

- `ema_init()` sets the smoothing shift and resets the filter as `ema_reset()` does. It returns 0, or `-EINVAL` if `shift` is greater than 15.
- `ema_reset()` makes the filter empty.
- `ema_update()` feeds one sample and returns the filtered value.
  - Initialisation rule: the first `ema_update()` after `ema_init()` or `ema_reset()` loads the filter with that sample and returns the sample unchanged.
  - Afterwards the output follows the real-valued recurrence `Y[n] = Y[n-1] + (x[n] - Y[n-1]) / 2^shift` (with `Y` of the first sample equal to that sample): every returned value must be within 2 of `Y[n]`.
  - Exact settling: whenever the input stays at a constant value `c`, the output must become exactly `c` within `16 * 2^shift` samples and then stay exactly `c` for as long as the input stays `c`. This holds whatever came before (rising and falling steps, small steps of 1 LSB, negative values, full-scale jumps).
  - No intermediate result may overflow, for any sequence of samples at any `shift`.
- Use integer arithmetic only (no `float` or `double`).

Put everything in one file with no separate header, and do not define `main()`.

Output ONLY the complete C source file.
