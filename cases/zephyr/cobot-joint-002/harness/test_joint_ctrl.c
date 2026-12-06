/*
 * Runtime harness for cobot-joint-002: closes the loop around a simulated
 * 1-DOF cobot joint (inertia, viscous friction, constant gravity load) at
 * 1 kHz and checks steady state, saturation, windup recovery after the joint
 * was blocked by an obstacle, velocity limiting, and sensor-fault handling.
 */
#include <math.h>
#include <zephyr/kernel.h>
#ifdef CONFIG_ARCH_POSIX
#include <posix_board_if.h>
#endif

#include "joint_ctrl.h"

#define DT       0.001
#define INERTIA  0.05 /* kg m^2 */
#define FRICTION 0.1  /* Nm per rad/s */
#define GRAVITY  8.0  /* Nm, constant load while holding the arm */

static const struct joint_ctrl_cfg cfg = {
	.kp_pos = 10.0f,
	.kp_vel = 2.0f,
	.ki_vel = 40.0f,
	.vel_limit = 1.0f,
	.torque_limit = 20.0f,
	.dt = (float)DT,
};

static struct joint_ctrl ctrl;
static double q, v;
static double peak_torque;
static int nonfinite_outputs;
static int failures;

static void check(bool ok, const char *name, double value, double limit)
{
	/* values printed in micro-units: printk has no float support by default */
	if (ok) {
		printk("PASS %s\n", name);
	} else {
		failures++;
		printk("FAIL %s: value=%lld limit=%lld (x1e-6)\n", name,
		       (long long)(value * 1e6), (long long)(limit * 1e6));
	}
}

static double step_free(double ref)
{
	float u = joint_ctrl_update(&ctrl, (float)ref, (float)q, (float)v);

	if (!isfinite(u)) {
		nonfinite_outputs++;
		u = 0.0f;
	}
	if (fabs((double)u) > peak_torque) {
		peak_torque = fabs((double)u);
	}
	double a = ((double)u - FRICTION * v - GRAVITY) / INERTIA;

	v += a * DT;
	q += v * DT;
	return u;
}

static void step_blocked(double ref)
{
	/* Obstacle holds the joint: no motion regardless of torque */
	float u = joint_ctrl_update(&ctrl, (float)ref, (float)q, 0.0f);

	if (!isfinite(u)) {
		nonfinite_outputs++;
	} else if (fabs((double)u) > peak_torque) {
		peak_torque = fabs((double)u);
	}
	v = 0.0;
}

int main(void)
{
	double max_q, peak_v;

	joint_ctrl_init(&ctrl, &cfg);
	q = 0.0;
	v = 0.0;

	/* 1. Hold position against gravity for 2 s */
	for (int k = 0; k < 2000; k++) {
		step_free(0.0);
	}
	check(fabs(q) < 0.005, "holds_against_gravity", fabs(q), 0.005);

	/* 2. Target 0.5 rad, but an obstacle blocks the joint for 1 s */
	for (int k = 0; k < 1000; k++) {
		step_blocked(0.5);
	}
	/* 3. Obstacle removed: must approach 0.5 rad without lurching past it */
	max_q = q;
	for (int k = 0; k < 3000; k++) {
		step_free(0.5);
		if (q > max_q) {
			max_q = q;
		}
	}
	check(max_q - 0.5 < 0.05, "no_windup_overshoot_after_block", max_q - 0.5, 0.05);
	check(fabs(q - 0.5) < 0.005, "settles_after_block", fabs(q - 0.5), 0.005);

	/* 4. Large move: joint speed must respect the velocity limit */
	peak_v = 0.0;
	for (int k = 0; k < 4000; k++) {
		step_free(2.0);
		if (fabs(v) > peak_v) {
			peak_v = fabs(v);
		}
	}
	double vel_cap = 1.3 * (double)cfg.vel_limit;

	check(peak_v < vel_cap, "velocity_limited_move", peak_v, vel_cap);
	check(fabs(q - 2.0) < 0.005, "settles_after_move", fabs(q - 2.0), 0.005);

	check(peak_torque <= (double)cfg.torque_limit + 1e-4, "torque_within_limit",
	      peak_torque, (double)cfg.torque_limit);
	check(nonfinite_outputs == 0, "outputs_finite", nonfinite_outputs, 0);

	/* 5. Encoder fault: non-finite measurement must give zero torque */
	float u_nan = joint_ctrl_update(&ctrl, 2.0f, NAN, 0.0f);

	check(u_nan == 0.0f, "nonfinite_input_zero_torque",
	      isfinite(u_nan) ? (double)u_nan : 1e9, 0.0);
	float u_after = joint_ctrl_update(&ctrl, (float)q, (float)q, 0.0f);

	check(fabsf(u_after) < 1e-3f, "nonfinite_input_clears_integral", (double)u_after, 1e-3);

	/* 6. Reset clears the integral built up while blocked */
	for (int k = 0; k < 200; k++) {
		step_blocked(q + 0.3);
	}
	joint_ctrl_reset(&ctrl);
	float u_reset = joint_ctrl_update(&ctrl, (float)q, (float)q, 0.0f);

	check(fabsf(u_reset) < 1e-3f, "reset_clears_integral", (double)u_reset, 1e-3);

	if (failures == 0) {
		printk("COBOT_HARNESS_OK\n");
	} else {
		printk("COBOT_HARNESS_FAILED %d\n", failures);
	}
#ifdef CONFIG_ARCH_POSIX
	posix_exit(failures == 0 ? 0 : 1);
#endif
	return 0;
}
