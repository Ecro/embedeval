/*
 * Cascaded position/velocity controller for a collaborative-robot joint.
 * Position P loop -> velocity reference (rate limited) -> velocity PI loop
 * with conditional-integration anti-windup -> saturated torque command.
 */
#include <math.h>

#include "joint_ctrl.h"

static float clampf(float x, float limit)
{
	if (x > limit) {
		return limit;
	}
	if (x < -limit) {
		return -limit;
	}
	return x;
}

void joint_ctrl_init(struct joint_ctrl *c, const struct joint_ctrl_cfg *cfg)
{
	c->cfg = *cfg;
	c->integ = 0.0f;
}

void joint_ctrl_reset(struct joint_ctrl *c)
{
	c->integ = 0.0f;
}

float joint_ctrl_update(struct joint_ctrl *c, float pos_ref, float pos_meas,
			float vel_meas)
{
	const struct joint_ctrl_cfg *k = &c->cfg;

	if (!isfinite(pos_ref) || !isfinite(pos_meas) || !isfinite(vel_meas)) {
		/* Sensor fault: no torque, and no stale integral on recovery */
		c->integ = 0.0f;
		return 0.0f;
	}

	float vel_ref = clampf(k->kp_pos * (pos_ref - pos_meas), k->vel_limit);
	float vel_err = vel_ref - vel_meas;
	float integ_next = c->integ + k->ki_vel * vel_err * k->dt;
	float unsat = k->kp_vel * vel_err + integ_next;

	/* Integrate only while unsaturated, or when the error unwinds the output */
	if (fabsf(unsat) <= k->torque_limit || (unsat > 0.0f) != (vel_err > 0.0f)) {
		c->integ = clampf(integ_next, k->torque_limit);
	}

	return clampf(k->kp_vel * vel_err + c->integ, k->torque_limit);
}
