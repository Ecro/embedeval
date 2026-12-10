Implement a discrete PID controller in C for a Zephyr RTOS 4.1 application. The caller runs it at a fixed sample time: it calls the update function exactly once every `dt` seconds with the latest setpoint and measurement (the controller itself does not read the clock).

Provide one statically allocated controller behind exactly these functions (they must not be `static`: the grader's tests call them):

- `void pid_init(float kp, float ki, float kd, float dt, float out_min, float out_max);`
  Stores the gains (all >= 0), the sample time `dt` in seconds (> 0) and the output limits (`out_min < out_max`), and resets the controller state as `pid_reset()` does.
- `void pid_reset(void);`
  Clears the controller state (integral term and derivative history); the gains, `dt` and limits are kept.
- `float pid_update(float setpoint, float measurement);`
  Runs one sample and returns the controller output.

Control law, with error `e = setpoint - measurement`:
1. Proportional term: `Kp * e`.
2. Integral term: accumulates `Ki * e * dt` every sample (`Ki` is per second, so a constant error `e` makes the integral term grow by `Ki * e` per second of samples).
3. Derivative term: acts on the measurement, not on the error, so that a step in the setpoint produces no derivative kick: `-Kd * (measurement - previous measurement) / dt`, with no extra filtering. On the first `pid_update()` after `pid_init()` or `pid_reset()` there is no previous measurement and the derivative term is 0.
4. The output is the sum of the three terms, clamped to `[out_min, out_max]`. Every value `pid_update()` returns must lie within the limits.
5. Integrator anti-windup: while the output is clamped, the integral term must not keep growing in the direction of the saturation, so that the controller leaves saturation as soon as the error calls for it and does not overshoot because of a wound-up integrator. Any of these methods is acceptable: conditional integration (do not integrate while the output is saturated and the error would push it further into saturation), clamping the integral term itself to `[out_min, out_max]`, or back-calculation with a tracking time constant no longer than `Kp / Ki`.

Use single-precision `float` arithmetic. Put everything in one file with no separate header, and do not define `main()`.

Output ONLY the complete C source file.
