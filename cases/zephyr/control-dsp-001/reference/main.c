/*
 * Discrete PID controller: fixed sample time, output clamping, conditional
 * integration anti-windup and derivative on measurement.
 */
#include <zephyr/kernel.h>
#include <stdbool.h>

struct pid_ctrl {
	float kp;
	float ki;
	float kd;
	float dt;
	float out_min;
	float out_max;
	float integral;
	float prev_meas;
	bool has_prev;
};

static struct pid_ctrl pid;

void pid_reset(void)
{
	pid.integral = 0.0f;
	pid.prev_meas = 0.0f;
	pid.has_prev = false;
}

void pid_init(float kp, float ki, float kd, float dt, float out_min, float out_max)
{
	pid.kp = kp;
	pid.ki = ki;
	pid.kd = kd;
	pid.dt = dt;
	pid.out_min = out_min;
	pid.out_max = out_max;
	pid_reset();
}

static float clampf(float v, float lo, float hi)
{
	if (v > hi) {
		return hi;
	}
	if (v < lo) {
		return lo;
	}
	return v;
}

float pid_update(float setpoint, float measurement)
{
	float error = setpoint - measurement;
	float p_term = pid.kp * error;
	float d_term = 0.0f;

	if (pid.has_prev) {
		d_term = -pid.kd * (measurement - pid.prev_meas) / pid.dt;
	}
	pid.prev_meas = measurement;
	pid.has_prev = true;

	/* Tentative integration; kept unless it drives the output further
	 * into the limit it is already at (conditional integration).
	 */
	float new_integral = pid.integral + pid.ki * error * pid.dt;
	float unclamped = p_term + new_integral + d_term;

	if ((unclamped > pid.out_max && error > 0.0f) ||
	    (unclamped < pid.out_min && error < 0.0f)) {
		unclamped = p_term + pid.integral + d_term;
	} else {
		pid.integral = new_integral;
	}

	return clampf(unclamped, pid.out_min, pid.out_max);
}
