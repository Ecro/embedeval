You are adding one module to an existing Zephyr RTOS 4.1 firmware project for an environmental sensor board. The project's other files are shown above: `bus.h`/`bus.c` (the shared I2C1 bus layer), `envlog.h`/`envlog.c` (the data log every sensor driver reports to) and `board.h` (board wiring). They are compiled into the same application. Do not copy, modify or redefine anything they define. Use their APIs and follow the conventions documented in their comments (locking, calling context, units). `i2c1_transfer()` and `board_tmp0_drdy_attach()` are implemented by the board code, which the platform provides: do not define them.

## Task: driver for the TMP0 temperature sensor

Write `main.c` with the driver for TMP0, a digital temperature sensor at I2C address `BOARD_TMP0_I2C_ADDR` on I2C1. Other drivers use I2C1 at the same time, each from its own thread.

### TMP0 datasheet (excerpt)

8-bit register pointer. A write transaction sets the pointer with its first byte; following bytes are written to consecutive registers. A read returns registers starting at the pointer, auto-incrementing.

| Reg  | Name     | Access | Description |
|------|----------|--------|-------------|
| 0x00 | STATUS   | RO     | bit 0 DRDY: a new conversion is available (cleared when TEMP_H is read). Other bits read 0. |
| 0x01 | TEMP_L   | RO     | Temperature, bits 7:0 |
| 0x02 | TEMP_H   | RO     | Temperature, bits 15:8 |
| 0x0F | WHO_AM_I | RO     | Always 0xA7 |
| 0x10 | CTRL     | RW     | bit 0 EN: continuous conversion. bits 2:1 ODR: 00 = 1 Hz, 01 = 10 Hz, 10 = 50 Hz, 11 = 100 Hz. bit 3 DRDY_EN: drive the DRDY pin (one rising edge each time a conversion completes). bits 7:4 reserved, write 0. Reset value 0x00. |

The temperature is a 16-bit two's-complement value, 1 LSB = 1/128 °C. Read TEMP_L and TEMP_H in a single read transaction: the sensor can complete a new conversion between two transactions, and the two halves would then come from different conversions.

### Driver requirements

```c
int tmp0_init(void);
uint32_t tmp0_error_count(void);
```

- `tmp0_init()` is called once, from a thread, before any conversion. It checks WHO_AM_I (return `-ENODEV` if it is not 0xA7), configures continuous conversion at 50 Hz with the DRDY pin enabled, installs the DRDY interrupt handler and returns 0 (a negative errno if something fails).
- For every conversion (every DRDY edge) the driver reads the temperature and reports it as one sample to the data log: quantity temperature, sensor `ENV_SENSOR_TMP0`, value and timestamp as the project's conventions define them. Any rounding of the value is acceptable. The driver must keep up with 50 Hz while the other drivers use the bus.
- If reading a conversion fails, do not retry it: count the failure, log nothing for that conversion, and carry on with the next DRDY. `tmp0_error_count()` returns the number of failed conversion reads since start-up.

`tmp0_init()` and `tmp0_error_count()` must not be `static`: the grader's tests call them. The grader plays the sensor and the other drivers.

Also write a `main()` that calls `tmp0_init()`; the grader does not judge `main()`'s output.

Output ONLY the complete C source file.
