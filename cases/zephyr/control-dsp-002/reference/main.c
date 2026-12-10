/*
 * Q15 FIR filter: circular delay line, 64-bit accumulator, round half up
 * and saturation to Q15.
 */
#include <zephyr/kernel.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define FIR_MAX_TAPS 64

static int16_t fir_coeffs[FIR_MAX_TAPS];
static int16_t fir_delay[FIR_MAX_TAPS];
static size_t fir_taps;
static size_t fir_head; /* index of the newest sample */

void fir_reset(void)
{
	memset(fir_delay, 0, sizeof(fir_delay));
	fir_head = 0;
}

int fir_init(const int16_t *coeffs, size_t num_taps)
{
	if (coeffs == NULL || num_taps == 0 || num_taps > FIR_MAX_TAPS) {
		return -EINVAL;
	}
	memcpy(fir_coeffs, coeffs, num_taps * sizeof(coeffs[0]));
	fir_taps = num_taps;
	fir_reset();
	return 0;
}

int16_t fir_process(int16_t sample)
{
	int64_t acc = 0;
	size_t idx;

	if (fir_taps == 0) {
		return 0;
	}

	fir_head = (fir_head + 1) % fir_taps;
	fir_delay[fir_head] = sample;

	idx = fir_head;
	for (size_t k = 0; k < fir_taps; k++) {
		acc += (int32_t)fir_coeffs[k] * fir_delay[idx];
		idx = (idx == 0) ? fir_taps - 1 : idx - 1;
	}

	/* Round half up: add 0.5 LSB, then an arithmetic shift floors. */
	acc = (acc + (1 << 14)) >> 15;

	if (acc > INT16_MAX) {
		return INT16_MAX;
	}
	if (acc < INT16_MIN) {
		return INT16_MIN;
	}
	return (int16_t)acc;
}
