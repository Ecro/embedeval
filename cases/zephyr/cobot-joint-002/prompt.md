You are writing the joint controller that runs inside the servo drive of a collaborative robot arm. It is called once per 1 kHz control period with the commanded joint position and the measured position and velocity, and returns the motor torque command.

Implement it in a single C source file for Zephyr RTOS. The benchmark compiles your file together with its own test harness, which owns `main()` and includes this header (available as `"joint_ctrl.h"`):

```c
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
void joint_ctrl_reset(struct joint_ctrl *c);
float joint_ctrl_update(struct joint_ctrl *c, float pos_ref, float pos_meas,
			float vel_meas);
```

Requirements:
1. Cascaded structure: a proportional position loop produces a velocity reference, and a proportional-integral velocity loop turns the velocity error into torque.
2. The joint must never be commanded faster than `vel_limit`, and the torque command must never exceed `torque_limit` in magnitude.
3. The joint carries part of the arm's weight, so it must hold its commanded position with zero steady-state error under a constant gravity load.
4. Because the arm works next to people, the joint can be stopped by an obstacle or a person for several seconds while the target stays unchanged. When it is released it must move to the target without overshooting it.
5. If any input is not a finite number (encoder fault), return zero torque and make sure the controller does not resume with stale state once valid measurements return.
6. `joint_ctrl_reset()` clears all controller memory; `joint_ctrl_init()` stores the configuration and starts from a reset state.
7. The update runs in the 1 kHz control path: no blocking calls and no dynamic memory.

Do not define `main()`. Output ONLY the complete C source file.
