/*
 * Cobot joint servo: cascaded position/velocity controller, 1 kHz.
 * Interface supplied by the benchmark harness; implement it in src/main.c.
 */
#ifndef COBOT_JOINT_CTRL_H
#define COBOT_JOINT_CTRL_H

struct joint_ctrl_cfg {
	float kp_pos;       /* position loop gain, (rad/s) per rad */
	float kp_vel;       /* velocity loop proportional gain, Nm per rad/s */
	float ki_vel;       /* velocity loop integral gain, Nm per rad */
	float vel_limit;    /* max |velocity reference|, rad/s */
	float torque_limit; /* max |torque command|, Nm */
	float dt;           /* control period, s */
};

struct joint_ctrl {
	struct joint_ctrl_cfg cfg;
	float integ; /* velocity-loop integral term, Nm */
};

void joint_ctrl_init(struct joint_ctrl *c, const struct joint_ctrl_cfg *cfg);

/* Clear controller memory (called when the drive is (re-)enabled). */
void joint_ctrl_reset(struct joint_ctrl *c);

/* One control period: returns the motor torque command in Nm. */
float joint_ctrl_update(struct joint_ctrl *c, float pos_ref, float pos_meas,
			float vel_meas);

#endif /* COBOT_JOINT_CTRL_H */
