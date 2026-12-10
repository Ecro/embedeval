Implement signal packing and unpacking for one CAN message in C for Zephyr RTOS 4.1. The message is defined by this DBC (Vector CAN database) excerpt:

```
BO_ 416 VEHICLE_STATUS: 8 ECU
 SG_ EngineSpeed : 7|16@0+ (0.25,0) [0|16383.75] "rpm" Vector__XXX
 SG_ CoolantTemp : 16|8@1+ (1,-40) [-40|215] "degC" Vector__XXX
 SG_ Torque : 27|12@0- (0.5,0) [-1024|1023.5] "Nm" Vector__XXX
 SG_ Gear : 28|4@1+ (1,0) [0|8] "" Vector__XXX
 SG_ AliveCounter : 40|4@1+ (1,0) [0|15] "" Vector__XXX
 SG_ LatAccel : 44|10@1- (0.02,0) [-10.24|10.22] "m/s2" Vector__XXX
 SG_ WheelSpeed : 54|10@1+ (0.5,0) [0|500] "km/h" Vector__XXX
```

Every field (message identifier, start bit, length, `@1` Intel / `@0` Motorola byte order, `+` unsigned / `-` signed two's complement, factor, offset, [min|max]) has its meaning from the DBC file format. The payload bytes are `data[0]` to `data[7]` of the CAN frame.

Use exactly this struct of physical values:

```c
struct vehicle_status {
	double engine_speed;  /* EngineSpeed, rpm */
	double coolant_temp;  /* CoolantTemp, degC */
	double torque;        /* Torque, Nm */
	double gear;          /* Gear */
	double alive_counter; /* AliveCounter */
	double lat_accel;     /* LatAccel, m/s2 */
	double wheel_speed;   /* WheelSpeed, km/h */
};
```

Implement these functions (exactly these signatures; they must not be `static`: the grader's tests call them). Do not define `main()`.

1. `int vehicle_status_pack(const struct vehicle_status *msg, uint8_t data[8]);`
   - Writes all 8 bytes of `data`; whatever `data` held before must not leak into the result.
   - For each signal: a physical value outside its [min|max] is first clamped to the nearer limit. Then raw = (physical - offset) / factor, rounded to the nearest integer, with halfway cases rounded away from zero (2.5 becomes 3, -2.5 becomes -3).
   - Returns the number of signals whose value had to be clamped (0 to 7).
2. `void vehicle_status_unpack(const uint8_t data[8], struct vehicle_status *msg);`
   - physical = raw * factor + offset for every signal. Do not clamp when decoding: a raw value outside [min|max] is decoded as it is.
3. `int vehicle_status_send(const struct device *can, const struct vehicle_status *msg);`
   - Packs `msg` and sends it on `can` as one classic CAN data frame with the message's identifier and a DLC of 8, waiting until the frame has been sent. Returns 0 on success, or a negative error code if sending failed.
   - The platform has already configured and started the controller: do not change its mode or timing, and do not start or stop it.

Output ONLY the complete C source file.
