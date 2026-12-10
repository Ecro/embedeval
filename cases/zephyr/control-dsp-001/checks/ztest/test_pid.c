/* Hidden behaviour tests for control-dsp-001 (not shown to the model).
 *
 * The suite drives the PID controller open loop and in closed loop around a
 * simulated first-order plant  y += dt/tau * (u - y)  (unity DC gain).
 */
#include <zephyr/ztest.h>
#include <math.h>

void pid_init(float kp, float ki, float kd, float dt, float out_min, float out_max);
void pid_reset(void);
float pid_update(float setpoint, float measurement);

#define DT 0.01f

static float lim_lo, lim_hi;

static void init(float kp, float ki, float kd, float lo, float hi)
{
	lim_lo = lo;
	lim_hi = hi;
	pid_init(kp, ki, kd, DT, lo, hi);
}

/* Prompt rule 4: every value pid_update() returns lies within the limits. */
static float update(float sp, float meas)
{
	float u = pid_update(sp, meas);

	zassert_false(isnan(u), "pid_update returned NaN");
	zassert_true(u >= lim_lo - 1e-4f && u <= lim_hi + 1e-4f,
		     "output %f outside [%f, %f]", (double)u, (double)lim_lo, (double)lim_hi);
	return u;
}

struct plant {
	double y;
	double tau;
};

static float plant_step(struct plant *p, float sp)
{
	float u = update(sp, (float)p->y);

	p->y += (double)DT / p->tau * ((double)u - p->y);
	return u;
}

/* Rules 1-3: with an integral term the loop removes steady-state error
 * (a P or PD controller leaves y = sp/2 on this unity-gain plant).
 */
ZTEST(control_dsp_001, test_1_tracks_without_steady_state_error)
{
	static const float sps[] = {30.0f, -20.0f};

	for (int s = 0; s < ARRAY_SIZE(sps); s++) {
		struct plant p = {.y = 0.0, .tau = 0.5};

		init(1.0f, 2.0f, 0.05f, -100.0f, 100.0f);
		for (int k = 0; k < 1000; k++) {
			plant_step(&p, sps[s]);
		}
		zassert_within(p.y, sps[s], 0.05, "setpoint %f: plant settled at %f",
			       (double)sps[s], p.y);
	}
}

/* Rule 4: the output is clamped exactly to the limits on both sides. */
ZTEST(control_dsp_001, test_2_output_clamped_to_limits)
{
	init(1.0f, 0.0f, 0.0f, -20.0f, 30.0f);
	zassert_within(update(1000.0f, 0.0f), 30.0f, 1e-4f, "large positive error");
	zassert_within(update(-1000.0f, 0.0f), -20.0f, 1e-4f, "large negative error");
	zassert_within(update(5.0f, 0.0f), 5.0f, 1e-4f, "unsaturated P output");
}

/* Rule 2: the integral term grows by Ki*e*dt per sample (Ki per second).
 * After n samples it holds n (or, if the sample is integrated after the
 * output is formed, n-1) increments.
 */
ZTEST(control_dsp_001, test_3_integral_rate_in_seconds)
{
	float u = 0.0f;

	init(0.0f, 2.0f, 0.0f, -100.0f, 100.0f);
	for (int k = 1; k <= 100; k++) {
		u = update(1.5f, 0.0f);
		if (k == 50 || k == 100) {
			float hi = 2.0f * 1.5f * DT * k;
			float lo = 2.0f * 1.5f * DT * (k - 1);

			zassert_true(u >= lo - 1e-3f && u <= hi + 1e-3f,
				     "after %d samples output %f, want %f..%f", k, (double)u,
				     (double)lo, (double)hi);
		}
	}
}

/* Rule 3: derivative on measurement, -Kd * dm/dt, unfiltered; zero on the
 * first update after init.
 */
ZTEST(control_dsp_001, test_4_derivative_on_measurement)
{
	init(0.0f, 0.0f, 0.5f, -100.0f, 100.0f);
	zassert_within(update(0.0f, 0.0f), 0.0f, 1e-4f,
		       "first update after init must have no derivative term");
	for (int k = 1; k <= 10; k++) {
		/* measurement rises 2 units/s: D = -0.5 * 2 = -1 */
		float u = update(0.0f, 0.02f * k);

		zassert_within(u, -1.0f, 1e-3f, "sample %d: output %f, want -1", k, (double)u);
	}
	for (int k = 9; k >= 0; k--) {
		/* falling measurement: D = +1 */
		float u = update(0.0f, 0.02f * k);

		zassert_within(u, 1.0f, 1e-3f, "falling sample %d: output %f, want +1", k,
			       (double)u);
	}
}

/* Rule 3: a setpoint step with a constant measurement changes the output
 * by the P term (plus at most one sample of integral), never by a
 * derivative kick of Kd * dsp/dt.
 */
ZTEST(control_dsp_001, test_5_no_derivative_kick_on_setpoint_step)
{
	float u;

	init(1.0f, 0.5f, 0.2f, -1000.0f, 1000.0f);
	for (int k = 0; k < 10; k++) {
		u = update(10.0f, 10.0f);
		zassert_within(u, 0.0f, 1e-4f, "zero error must give zero output");
	}
	/* step +20: P = 20, one integral sample = 0.5*20*0.01 = 0.1 */
	u = update(30.0f, 10.0f);
	zassert_true(u >= 20.0f - 1e-3f && u <= 20.1f + 1e-3f,
		     "output %f after the setpoint step, want 20..20.1 (no kick)", (double)u);
	u = update(30.0f, 10.0f);
	zassert_true(u >= 20.0f - 1e-3f && u <= 20.2f + 1e-3f,
		     "output %f one sample later, want 20..20.2", (double)u);
	/* step back down */
	u = update(10.0f, 10.0f);
	zassert_true(fabsf(u) <= 0.2f + 1e-3f,
		     "output %f after stepping back, want only the integral (<= 0.2)",
		     (double)u);
}

/* pid_reset()/pid_init() clear the integral and the derivative history:
 * the first update afterwards is the P term plus at most one integral
 * sample, whatever measurement the previous run ended on.
 */
ZTEST(control_dsp_001, test_6_reset_clears_state)
{
	float u;

	init(1.0f, 1.0f, 0.5f, -100.0f, 100.0f);
	for (int k = 0; k < 200; k++) {
		update(10.0f, 0.0f);
	}
	pid_reset();
	u = update(5.0f, 3.0f);
	zassert_true(u >= 2.0f - 1e-3f && u <= 2.02f + 1e-3f,
		     "first output after pid_reset() %f, want 2..2.02", (double)u);

	for (int k = 0; k < 200; k++) {
		update(10.0f, 0.0f);
	}
	init(1.0f, 1.0f, 0.5f, -100.0f, 100.0f);
	u = update(5.0f, 3.0f);
	zassert_true(u >= 2.0f - 1e-3f && u <= 2.02f + 1e-3f,
		     "first output after pid_init() %f, want 2..2.02", (double)u);
}

/* Rule 5: a large step on a slow plant keeps the output at out_max for
 * seconds. Without anti-windup the integrator overshoots by ~23%; every
 * accepted method stays under 4% here. Allowed: 10% of the step.
 */
ZTEST(control_dsp_001, test_7_no_windup_overshoot_after_long_saturation)
{
	struct plant p = {.y = 0.0, .tau = 5.0};
	double peak = 0.0;
	int saturated = 0;

	init(4.0f, 2.0f, 0.0f, 0.0f, 100.0f);
	for (int k = 0; k < 6000; k++) {
		float u = plant_step(&p, 80.0f);

		if (u >= 100.0f - 1e-4f) {
			saturated++;
		}
		peak = MAX(peak, p.y);
	}
	zassert_true(saturated > 100, "output never stayed saturated (%d samples)", saturated);
	zassert_true(peak <= 88.0, "overshoot to %f on a step to 80 (integrator wound up)",
		     peak);
	zassert_within(p.y, 80.0, 0.1, "plant ended at %f, want 80", p.y);
}

/* Rule 5: after 20 s at an unreachable setpoint the output must leave the
 * limit promptly once the error changes sign (a wound-up integrator holds
 * it there for ~8 s), and the loop must settle on the new setpoint.
 */
static void windup_recovery(float lo, float hi, float sp_far, float sp_new, float limit)
{
	struct plant p = {.y = 0.0, .tau = 0.5};
	int left = -1;

	init(2.0f, 4.0f, 0.0f, lo, hi);
	for (int k = 0; k < 2000; k++) {
		plant_step(&p, sp_far);
	}
	for (int k = 0; k < 800; k++) {
		float u = plant_step(&p, sp_new);

		if (left < 0 && fabsf(u - limit) > 1e-3f) {
			left = k;
		}
	}
	zassert_true(left >= 0 && left < 100,
		     "output stayed at %f for %d samples after the setpoint became reachable",
		     (double)limit, left < 0 ? 800 : left);
	zassert_within(p.y, sp_new, 0.5, "8 s after the change the plant is at %f, want %f",
		       p.y, (double)sp_new);
}

ZTEST(control_dsp_001, test_8_windup_recovery_high_side)
{
	windup_recovery(0.0f, 100.0f, 150.0f, 40.0f, 100.0f);
}

ZTEST(control_dsp_001, test_9_windup_recovery_low_side)
{
	windup_recovery(-100.0f, 0.0f, -150.0f, -40.0f, -100.0f);
}

ZTEST_SUITE(control_dsp_001, NULL, NULL, NULL, NULL, NULL);
