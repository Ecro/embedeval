/*
 * Coil current PI controller, run from the 20 kHz control interrupt.
 *
 * Signals are Q15 fractions of the power stage full scales (10 A, 24 V).
 * Normalised gains: Kp' = Kp * I_FS / V_FS = 3.0 * 10 / 24 = 1.25, which
 * Q15 cannot hold, so it is stored as 0.625 << 1; Ki' * Ts = 600 * 10 / 24
 * * 50e-6 = 0.0125. The integrator is Q31: its per-period increment for a
 * small error is far below one Q15 LSB.
 */
#include <stdint.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "power_stage.h"
#include "qmath.h"

#define CTRL_TARGET_MAX_MA 9000

#define KP_MANT  Q15(0.625) /* Kp' = 1.25 = 0.625 * 2^1 */
#define KP_SHIFT 1
#define KI_TS    Q15(0.0125) /* Ki' * Ts */

static volatile q15_t target_q15;
static q31_t integ; /* Q31 of the voltage full scale */

void ctrl_set_target_ma(int32_t ma)
{
	if (ma > CTRL_TARGET_MAX_MA) {
		ma = CTRL_TARGET_MAX_MA;
	} else if (ma < -CTRL_TARGET_MAX_MA) {
		ma = -CTRL_TARGET_MAX_MA;
	}
	/* mA -> Q15 of PS_CURRENT_FS_MA, rounded to nearest */
	int32_t num = ma * 32768;
	int32_t q = (num + (num >= 0 ? PS_CURRENT_FS_MA / 2 : -PS_CURRENT_FS_MA / 2)) /
		    PS_CURRENT_FS_MA;

	target_q15 = (q15_t)q;
}

void ctrl_step(void)
{
	const q31_t lim = q31_from_q15(PS_V_LIMIT_Q15);
	q15_t meas = ps_read_current();
	q15_t err = q15_sub(target_q15, meas); /* saturates beyond full scale */
	q31_t err31 = q31_from_q15(err);
	q31_t p = q31_mul_q15_shl(err31, KP_MANT, KP_SHIFT);

	integ = q31_add(integ, q31_mul_q15(err31, KI_TS));

	/* anti-windup: the integrator only takes what the bridge can still give */
	if (p < lim && p > -lim) {
		integ = q31_clamp(integ, q31_sub(-lim, p), q31_sub(lim, p));
	}
	integ = q31_clamp(integ, -lim, lim);

	q31_t v = q31_clamp(q31_add(p, integ), -lim, lim);

	ps_set_voltage(q15_from_q31(v));
}

int main(void)
{
	ctrl_set_target_ma(0);
	printk("coil current controller ready\n");
	return 0;
}
