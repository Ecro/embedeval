You are adding a driver to an existing Zephyr RTOS 4.1 firmware project. The project's other files are shown above: `devmodel.h`/`devmodel.c` (the project's device model and runtime power management) and `board.h`/`board.c` (the board's SPI controller and sensor power rail). They are part of the build: do not copy, modify or redefine anything they define, and do not define `plat_spi_xfer()` or `plat_rail_set()` (the platform provides them). Follow the conventions documented in their comments.

## The chip

Write the driver for an XA-3 three-axis accelerometer. It is connected to `spi0` and powered from the `vdd_sens` rail.

SPI protocol: every access is one transfer. The first byte is the command: bit 7 = 1 for a read, 0 for a write; bits 6:0 are the register address. The data bytes follow; for multi-byte accesses the address auto-increments. In a read, the byte received while the command is sent is undefined and the following bytes are the register contents.

| Address     | Name                  | Access | Reset |
|-------------|-----------------------|--------|-------|
| 0x0F        | WHO_AM_I              | RO     | 0x5A  |
| 0x20        | CTRL                  | RW     | 0x00  |
| 0x28 - 0x2D | OUT_X_L ... OUT_Z_H   | RO     | 0x00  |

Other addresses are reserved: do not access them.

- **CTRL** bits 7:4 ODR (output data rate): 0 = power-down, 1 = 12.5 Hz, 2 = 25 Hz, 3 = 50 Hz, 4 = 100 Hz, 5 = 200 Hz. Bits 3:2 FS (full scale): 0 = ±2 g, 1 = ±4 g, 2 = ±8 g, 3 = ±16 g. Bits 1:0 are reserved and must be written as 0.
- **OUT_X_L ... OUT_Z_H**: X, Y and Z, each a 16-bit two's-complement value, low byte first (X_L, X_H, Y_L, Y_H, Z_L, Z_H). Full scale ±FS maps to ±32768 counts. The outputs are valid as soon as ODR is non-zero and read 0 in power-down.

## The driver

- Device name `"accel0"`. While the driver's device is active, the chip runs at 100 Hz with ±8 g full scale. Whenever the driver's device is suspended, the chip must be in power-down (ODR = 0), even when the rail stays on because other chips share it.
- Its `init()` reads WHO_AM_I and fails with `-ENODEV` if it is not 0x5A.
- Implement these functions, which must not be `static` (the grader's tests call them):

```c
int accel_register(void);
int accel_read_mg(int32_t xyz_mg[3]);
```

- `accel_register()` registers the driver's device with the device model and returns the result. It is called before `dm_init_all()`, and may be called before or after `board_devices_register()`.
- `accel_read_mg()` takes one reading and stores X, Y and Z in milli-g (any rounding within 1 mg is fine). Returns 0 on success, `-ENODEV` if the device is not ready, or, if an SPI transfer needed for the reading fails (including any that restore the chip's configuration), that negative errno.

Also write a `main()` that registers the board devices and the driver, initialises the device model and prints a reading once per second. The grader calls the functions above itself and does not run `main()`.

Output ONLY the complete C source file.
