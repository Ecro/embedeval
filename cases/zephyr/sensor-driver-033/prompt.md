Write the driver for a digital temperature probe in a Zephyr RTOS 4.1 firmware (C).

The probe's I2C registers (datasheet excerpt; multi-byte reads auto-increment the register address):

| Address | Name | Description | Power-up value |
|---------|------|-------------|----------------|
| 0x0F | WHO_AM_I | Always reads 0xA7 | 0xA7 |
| 0x20 | CTRL | Bit 0 RUN: 1 = convert continuously, one conversion every 10 ms; 0 = standby, no conversions. Other bits: write 0 | 0x00 |
| 0x27 | STATUS | Bit 0 DRDY: a conversion has completed since TEMP_H was last read. Cleared by reading TEMP_H | 0x00 |
| 0x28 | TEMP_L | Result of the last completed conversion, low byte | 0x00 |
| 0x29 | TEMP_H | Result of the last completed conversion, high byte | 0x00 |

The result is a signed 16-bit two's-complement value, 1 LSB = 1/128 °C. The probe's measurement range is -40 °C to +125 °C.

The platform provides these functions (the I2C address is already set); your file must declare them but must NOT define them:

```c
/* Reads len bytes starting at register reg. Returns 0, or -EIO if the probe
 * did not acknowledge (buf contents are then undefined). */
int probe_i2c_read(uint8_t reg, uint8_t *buf, size_t len);
/* Writes one register. Returns 0, or -EIO if the probe did not acknowledge. */
int probe_i2c_write(uint8_t reg, uint8_t val);
```

Implement:

```c
int tsens_init(void);
int tsens_read(int32_t *mdeg_c);
```

- `tsens_init()` is called once at boot.
- The application calls `tsens_read()` from one thread, at most once every 20 ms. It may sleep, but must return within 50 ms.
- On success `tsens_read()` returns 0 and stores the temperature in milli-degrees Celsius, as measured by the probe at most 20 ms before the call returns. When it cannot provide such a value it returns a negative errno code.

Operating conditions: the probe sits at the end of a 2 m cable with a connector. A technician can unplug it and plug it (or another probe) back in at any moment while the firmware runs, also between two `tsens_read()` calls, and the probe may be missing at boot. A probe that is plugged in starts in its power-up state. Electrical noise on the cable can make an individual transfer fail, or corrupt the data bytes of an individual read without the transfer reporting an error.

Whenever a probe is connected, the firmware must get readings: within 200 ms after a probe is plugged in, or after a disturbance ends, `tsens_read()` must succeed again.

`tsens_init()` and `tsens_read()` must not be `static`: the grader's tests call them. `main()` may call `tsens_init()`, print a few readings with `printk` and return 0.

Output ONLY the complete C source file.
