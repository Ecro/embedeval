/*
 * Integer EMA low-pass, alpha = 1 / 2^shift.
 *
 * The state keeps `shift` fractional bits (acc = y * 2^shift), so the
 * update  acc += x - (acc >> shift)  never loses the remainder that the
 * naive  y += (x - y) >> shift  throws away: the output acc >> shift settles
 * exactly on a constant input from either side.
 */
#include <zephyr/kernel.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>

#define EMA_MAX_SHIFT 15

static unsigned int ema_shift;
static int32_t ema_acc; /* |acc| <= 32768 * 2^15 = 2^30: fits int32_t */
static bool ema_loaded;

void ema_reset(void)
{
	ema_acc = 0;
	ema_loaded = false;
}

int ema_init(unsigned int shift)
{
	if (shift > EMA_MAX_SHIFT) {
		return -EINVAL;
	}
	ema_shift = shift;
	ema_reset();
	return 0;
}

int16_t ema_update(int16_t sample)
{
	if (!ema_loaded) {
		ema_acc = (int32_t)sample * ((int32_t)1 << ema_shift);
		ema_loaded = true;
		return sample;
	}

	/* acc >> shift floors (arithmetic shift), so the output is always
	 * within [-32768, 32767] and acc stays within +-2^30.
	 */
	ema_acc += (int32_t)sample - (ema_acc >> ema_shift);
	return (int16_t)(ema_acc >> ema_shift);
}
