Write the link supervisor of a Zephyr RTOS 4.1 telemetry node (C).

The node's time base is a hardware counter, read through this function. The platform provides it; your file must declare it but must NOT define it:

```c
/* Free-running 32-bit counter, 1 tick = 1 us. It counts up and wraps from
 * 0xFFFFFFFF to 0. It is not reset at boot and can hold any value then. */
uint32_t hw_ticks_us(void);
```

Measure all time with `hw_ticks_us()`; do not use kernel uptime, kernel timers or sleeping.

Implement:

```c
void sup_init(void);
void sup_frame_received(void);
bool sup_link_up(void);
bool sup_heartbeat_due(void);
void sup_quiet(uint32_t ms);
```

- `sup_init()` is called once at boot, before any other `sup_` function.
- `sup_frame_received()` is called each time a valid frame arrives from the gateway.
- `sup_link_up()` returns true if a frame was received less than 500 ms ago, and false otherwise (also when no frame has been received since boot).
- `sup_heartbeat_due()`: the main loop calls it at least every 100 ms for as long as the device runs, and sends a heartbeat each time it returns true. It returns true when at least 1000 ms have passed since it last returned true (since `sup_init()`, for the first heartbeat) and no quiet period is in progress; otherwise it returns false.
- `sup_quiet(ms)` starts a quiet period of `ms` milliseconds (at most 600000) from now, replacing any quiet period in progress. No heartbeat is due during a quiet period.

All functions are called from the same thread.

Operating conditions: the node is installed for years without a reboot. The gateway can be switched off for hours or days and then switched on again, after which frames arrive again.

`sup_init()`, `sup_frame_received()`, `sup_link_up()`, `sup_heartbeat_due()` and `sup_quiet()` must not be `static`: the grader's tests call them. `main()` may call `sup_init()`, print a banner with `printk` and return 0.

Output ONLY the complete C source file.
