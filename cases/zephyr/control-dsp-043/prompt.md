You are adding one module to an existing Zephyr RTOS 4.1 firmware project for a coil driver. The project's other files are shown above: `qmath.h`/`qmath.c` (the project's fixed-point library) and `power_stage.h`/`power_stage.c` (current sense and H-bridge). They are compiled into the same application. Do not copy, modify or redefine anything they define. Use their APIs and follow the conventions documented in their comments (formats, full scales, limits, calling context). `bsp_adc_current_sample()` and `bsp_bridge_write()` are board code, which the platform provides: do not define them, and do not call them yourself.

## Task: coil current controller

Write `main.c` with a PI controller that makes the coil current follow a target.

```c
void ctrl_set_target_ma(int32_t ma);
void ctrl_step(void);
```

- `ctrl_set_target_ma()` sets the target current in milliamperes. It is called from threads at any time, while the controller runs. Targets beyond ±9000 mA are clamped to ±9000 mA.
- `ctrl_step()` is called by the board's PWM period interrupt every 50 µs (20 kHz); you do not set that interrupt up. Each call reads the coil current once, runs one step of the controller and commands the bridge voltage once.
- Control law: parallel PI, v = Kp·e + Ki·∫e dt, with e = target − measured current, Kp = 3.0 V/A and Ki = 600 V/(A·s).
- The bridge voltage is limited (see `power_stage.h`). While the output is at its limit (a large step, or a coil fault during which no current can flow), the controller must not wind up. The connector of the coil can open for any length of time and then reconnect; for any target of 5 A or more in magnitude, the current after the reconnection must not overshoot the target by more than 5%.
- Accuracy: 100 ms after a target change, the coil current must be within ±2 mA of the target and stay there.
- The coil is a 2 Ω / 2 mH load; the controller does not need these values, they are given so you can check your design.
- The MCU has no FPU: no floating point at run time.

`ctrl_set_target_ma()` and `ctrl_step()` must not be `static`: the grader's tests call them, simulating the coil and the power stage hardware.

Also write a `main()` that sets the target to 0; the grader does not judge `main()`'s output.

Output ONLY the complete C source file.
