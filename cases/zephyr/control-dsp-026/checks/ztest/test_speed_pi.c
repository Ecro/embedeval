/* Hidden behaviour tests for control-dsp-026 (not shown to the model).
 *
 * The tests call pi_reset()/pi_step() directly, as the control timer does,
 * and compare every output with the controller documented in the file
 * header, evaluated here without overflow (64-bit):
 *
 *     integ += err * KI            (clamped to +-OUT_MAX << 16)
 *     out    = (err * KP + integ) >> 16 (clamped to +-OUT_MAX)
 *
 * An output may differ from it by 1 (rounding of the final shift); inputs
 * stay within the +-6000 rpm the header states.
 */
#include <zephyr/ztest.h>
#include <stdint.h>
#include <stdlib.h>

void pi_reset(void);
int16_t pi_step(int16_t setpoint, int16_t measured);

#define KP 163840
#define KI 5242
#define OUT_MAX 32767
#define INTEG_MAX ((int64_t)OUT_MAX << 16)

/* Board support the firmware's control timer uses (not exercised here). */
int16_t tacho_read_rpm(void)
{
	return 0;
}

void pwm_set_command(int16_t cmd)
{
	ARG_UNUSED(cmd);
}

static int64_t model_integ;

static void model_reset(void)
{
	model_integ = 0;
}

static int32_t model_step(int16_t sp, int16_t meas)
{
	int64_t err = (int64_t)sp - meas;

	model_integ += err * KI;
	model_integ = CLAMP(model_integ, -INTEG_MAX, INTEG_MAX);

	int64_t out = (err * KP + model_integ) >> 16;

	return (int32_t)CLAMP(out, -OUT_MAX, OUT_MAX);
}

/* Run one step on both; fail on the first output that differs by more than 1. */
static int16_t step_both(int k, int16_t sp, int16_t meas)
{
	int16_t got = pi_step(sp, meas);
	int32_t want = model_step(sp, meas);

	zassert_true(abs((int32_t)got - want) <= 1,
		     "step %d (setpoint %d, measured %d): output %d, documented controller "
		     "gives %d",
		     k, sp, meas, got, want);
	return got;
}

static void reset_both(void *f)
{
	ARG_UNUSED(f);
	pi_reset();
	model_reset();
}

/* Simple drive model: speed follows the command with a 50 ms time constant. */
static int16_t plant(int16_t speed, int16_t cmd)
{
	int32_t target = (int32_t)cmd * 6000 / OUT_MAX;

	return (int16_t)(speed + (target - speed) / 50);
}

/* No regression: normal closed-loop operation, far from saturation. */
ZTEST(speed_pi, test_a_closed_loop_step_response)
{
	int16_t speed = 0;

	for (int k = 0; k < 3000; k++) {
		int16_t sp = (k < 1500) ? 1500 : -800;
		int16_t cmd = step_both(k, sp, speed);

		speed = plant(speed, cmd);
	}
	zassert_true(abs(speed - (-800)) < 40, "loop did not settle: speed %d", speed);
}

/*
 * Bug report: when the conveyor jams (setpoint 1500 rpm, measured 0) the
 * drive reverses at full power after ~0.24 s and hammers back and forth.
 * Header: the output saturates and the integrator is limited, so it must
 * stay at full forward for as long as the jam lasts.
 */
ZTEST(speed_pi, test_b_jam_holds_full_forward)
{
	int16_t out = 0;

	for (int k = 0; k < 3000; k++) {
		out = step_both(k, 1500, 0);
		zassert_true(out >= 0, "step %d: output %d reversed during a forward jam", k, out);
	}
	zassert_equal(out, OUT_MAX, "output %d after 3 s of jam, want %d", out, OUT_MAX);
}

/* The same in reverse, with the largest error the speed range allows. */
ZTEST(speed_pi, test_c_reverse_jam_largest_error)
{
	int16_t out = 0;

	for (int k = 0; k < 3000; k++) {
		out = step_both(k, -6000, 6000);
		zassert_true(out <= 0, "step %d: output %d went forward during a reverse jam", k,
			     out);
	}
	zassert_equal(out, -OUT_MAX, "output %d after 3 s of jam, want %d", out, -OUT_MAX);
}

/*
 * After a jam the integrator is at its limit, not wound up beyond it, so the
 * controller recovers as the documented (clamped) controller does.
 */
ZTEST(speed_pi, test_d_recovery_after_jam)
{
	for (int k = 0; k < 2000; k++) {
		step_both(k, 3000, 0);
	}
	int16_t speed = 3000;

	for (int k = 2000; k < 5000; k++) {
		int16_t cmd = step_both(k, 0, speed);

		speed = plant(speed, cmd);
	}
	zassert_true(abs(speed) < 60, "drive did not come back to 0 rpm: %d", speed);
}

/* Arbitrary setpoint/measurement sequences over the whole stated range. */
ZTEST(speed_pi, test_e_random_sequences)
{
	uint32_t s = 12345u;

	for (int k = 0; k < 30000; k++) {
		s = s * 1664525u + 1013904223u;
		/* hold each input pair for a while so the integrator saturates too */
		static int16_t sp, meas;

		if ((k % 400) == 0) {
			sp = (int16_t)((int32_t)((s >> 4) % 12001u) - 6000);
			meas = (int16_t)((int32_t)(((s * 2654435761u) >> 8) % 12001u) - 6000);
		}
		step_both(k, sp, meas);
	}
}

ZTEST_SUITE(speed_pi, NULL, NULL, reset_both, NULL, NULL);
