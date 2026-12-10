Implement a fixed-point FIR filter in C for a Zephyr RTOS 4.1 application running on a microcontroller without an FPU. Coefficients, input samples and output samples are all signed Q15 (`int16_t`, value = raw / 32768).

Provide one statically allocated filter behind exactly these functions (they must not be `static`: the grader's tests call them):

```c
#define FIR_MAX_TAPS 64

int fir_init(const int16_t *coeffs, size_t num_taps);
void fir_reset(void);
int16_t fir_process(int16_t sample);
```

- `fir_init()` copies the `num_taps` coefficients (the caller may reuse its array afterwards) and clears the delay line. It returns 0 on success, or `-EINVAL` if `coeffs` is NULL, `num_taps` is 0 or `num_taps` is greater than `FIR_MAX_TAPS`.
- `fir_reset()` clears the delay line (all past input samples become 0) and keeps the coefficients.
- `fir_process()` takes one new input sample `x[n]` and returns one output sample:
  `y[n] = sum over k = 0 .. num_taps-1 of h[k] * x[n-k]`,
  where `h[k]` is `coeffs[k]` (so `h[0]` multiplies the newest sample) and inputs from before the last `fir_init()`/`fir_reset()` count as 0.
  - Accumulate the Q30 products exactly in an accumulator wide enough that no combination of `FIR_MAX_TAPS` coefficients and samples can overflow it.
  - Convert the Q30 sum to Q15 by rounding to nearest with ties toward positive infinity: the result is `floor(sum / 2^15 + 1/2)` (that is, add `2^14`, then divide by `2^15` rounding toward negative infinity). This rule applies to negative sums too.
  - Saturate the rounded result to the Q15 range `[-32768, 32767]` instead of letting it wrap.

Put everything in one file with no separate header, and do not define `main()`.

Output ONLY the complete C source file.
