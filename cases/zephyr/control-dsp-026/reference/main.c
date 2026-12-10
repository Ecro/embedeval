/*
 * speed_pi.c - PI speed controller for the conveyor drive.
 *
 * pi_step() runs at 1 kHz from the control timer: it takes the speed
 * setpoint and the tachometer reading (rpm, within +-6000) and returns the
 * PWM command for the H-bridge, -32767..32767 (negative = reverse).
 *
 * Fixed point: KP and KI are Q16.16. The integrator holds the integral term
 * in PWM units scaled by 2^16 and is limited to the output range, so it does
 * not wind up while the output is saturated:
 *
 *     integ += err * KI                (clamped to +-OUT_MAX << 16)
 *     out    = (err * KP + integ) >> 16 (clamped to +-OUT_MAX)
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <stdint.h>

/* Board support (not in this file). */
int16_t tacho_read_rpm(void);
void pwm_set_command(int16_t cmd);

#define KP_Q16 163840 /* 2.5 */
#define KI_Q16 5242   /* 0.08 per 1 ms step */
#define OUT_MAX 32767
#define INTEG_MAX ((int32_t)OUT_MAX << 16)

static int32_t integ;
static volatile int16_t setpoint_rpm;

void pi_reset(void)
{
	integ = 0;
}

int16_t pi_step(int16_t setpoint, int16_t measured)
{
	int32_t err = (int32_t)setpoint - measured;

	/*
	 * INTEG_MAX is within 2^16 of INT32_MAX, so both sums below can
	 * exceed 32 bits before they are clamped: do them in 64 bits.
	 */
	int64_t i = (int64_t)integ + (int64_t)err * KI_Q16;

	if (i > INTEG_MAX) {
		i = INTEG_MAX;
	} else if (i < -INTEG_MAX) {
		i = -INTEG_MAX;
	}
	integ = (int32_t)i;

	int64_t out = ((int64_t)err * KP_Q16 + integ) >> 16;

	if (out > OUT_MAX) {
		out = OUT_MAX;
	} else if (out < -OUT_MAX) {
		out = -OUT_MAX;
	}
	return (int16_t)out;
}

static void control_tick(struct k_timer *t)
{
	ARG_UNUSED(t);
	pwm_set_command(pi_step(setpoint_rpm, tacho_read_rpm()));
}

K_TIMER_DEFINE(control_timer, control_tick, NULL);

void speed_set(int16_t rpm)
{
	setpoint_rpm = rpm;
}

int main(void)
{
	pi_reset();
	speed_set(1500);
	k_timer_start(&control_timer, K_MSEC(1), K_MSEC(1));
	printk("conveyor drive: PI running at 1 kHz\n");
	return 0;
}
