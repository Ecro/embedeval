Write the sample-acquisition module of a Zephyr RTOS 4.1 vibration monitor (C).

An ADC produces one 16-bit sample every 50 µs (20 kHz). Its interrupt handler calls your function `adc_sample_isr()` with each sample, in interrupt context. Your module must pass the samples, from a thread, to the signal-processing library. The platform provides the library; your file must declare these functions but must NOT define them:

```c
/* Processes n samples that follow the ones passed before. Thread context only;
 * takes about 2 us per sample. */
void dsp_push(const uint16_t *samples, size_t n);
/* Tells the library that `lost` samples are missing at this point of the
 * stream, between the samples already passed and the next ones.
 * Thread context only. */
void dsp_gap(uint32_t lost);
```

Implement:

```c
void acq_init(void);                  /* called once at boot, before the ADC interrupt is enabled */
void adc_sample_isr(uint16_t sample); /* called from the ADC interrupt for every sample */
```

`acq_init()` sets up the module and starts whatever thread it needs.

Operating conditions: the processing thread competes with higher-priority work (the radio stack). In normal operation that work can keep it from running for up to 20 ms at a time; during fault recovery, for several seconds. Sample buffering may use at most 4 KB of RAM.

Requirements: the library must receive the samples exactly as the ADC delivered them, in order. While the thread is kept from running for no more than 20 ms, no sample may be lost. Longer hold-offs may lose samples, but then the library must be told with `dsp_gap()` exactly how many samples are missing, at the point in the stream where they are missing.

`acq_init()` and `adc_sample_isr()` must not be `static`: the grader's tests call them. Do not define `main()`.

Output ONLY the complete C source file.
