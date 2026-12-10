# Bug report: conveyor drive hammers back and forth when the belt jams

**Component:** `main.c` (PI speed controller, shown above), Zephyr RTOS 4.1.

**What it should do:** the controller documented in the file header. When the belt is blocked the speed error stays large, so the command should saturate at full drive in the requested direction and stay there until the jam clears or the supervisor stops the drive; it must never reverse on its own.

**Observed on the test rig:** belt blocked by hand, setpoint 1500 rpm, tachometer reading 0. PWM command logged every millisecond from the start of the jam:

```
t=  0 ms  cmd   3870
t=  1 ms  cmd   3990
 ...      (rises by 120 per step)
t=238 ms  cmd  32425
t=239 ms  cmd  32545
t=240 ms  cmd  32665
t=241 ms  cmd -32751
t=242 ms  cmd -32631
t=243 ms  cmd -32511
 ...
```

The motor slams into full reverse, ramps back, and the pattern repeats for as long as the jam lasts. The same happens in reverse when the drive is commanded backwards and blocked. In normal operation (no jam, error of a few hundred rpm at most) the controller has worked for years and its response must not change.

**Constraints for the fix:**
- `tacho_read_rpm()` and `pwm_set_command()` are provided by the platform: keep the declarations, do not define them.
- `pi_step()` and `pi_reset()` are also called by the drive's self-test: keep them with the same signatures and not `static`.
- Keep the documented controller: same gains, same integrator limit and output range, same order of operations. Speeds stay within +-6000 rpm.

Return the complete corrected `main.c`.

Output ONLY the complete C source file.
