Write a register-level driver for the TMR0 timer/counter peripheral described below, as a single C file for a Zephyr RTOS 4.1 application.

## Platform register access

The driver must touch the peripheral only through these two accessor functions. The platform provides them; your file must declare them exactly as shown and must NOT define them:

```c
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);
```

Each accessor call takes about 1 µs. Do not dereference peripheral addresses directly.

## TMR0 datasheet

Base address: `0x40010000`. All registers are 32 bits wide and must be accessed as whole 32-bit words.

| Offset | Name   | Access | Reset value  |
|--------|--------|--------|--------------|
| 0x00   | CTRL   | RW     | 0x00000000   |
| 0x04   | LOAD   | RW     | 0x00000000   |
| 0x08   | CNT    | RO     | 0x00000000   |
| 0x0C   | STATUS | see below | 0x00000000 |

No other offsets are implemented; do not access them.

### CTRL (0x00)

| Bits  | Field  | Description |
|-------|--------|-------------|
| 0     | EN     | 1 = counter runs. Setting EN restarts CNT from 0. |
| 2:1   | MODE   | 0b00 = free-running (CNT counts up to 0xFFFFFFFF, wraps to 0 and sets OVF); 0b01 = periodic (CNT counts 0..LOAD, then restarts at 0 and sets OVF); 0b10 = one-shot (CNT counts 0..LOAD, sets OVF, then hardware clears EN); 0b11 = reserved, must never be written. |
| 3     | IRQEN  | Overflow interrupt enable. Owned by the interrupt set-up code. |
| 7:4   | -      | Reserved: read as 0, must be written as 0. |
| 15:8  | PRESC  | Prescaler. The counter clock is 1 MHz / (PRESC + 1). |
| 16    | DBGFRZ | Freeze the counter while the CPU is halted by a debugger. Owned by the debug agent. |
| 31:17 | -      | Reserved: read as 0, must be written as 0. |

### LOAD (0x04)

Reload/terminal value for the periodic and one-shot modes (unused in free-running mode).

### CNT (0x08)

Current counter value. Read-only; writes are ignored.

### STATUS (0x0C)

| Bits  | Field  | Access | Description |
|-------|--------|--------|-------------|
| 0     | OVF    | W1C    | Set by hardware on overflow/reload. |
| 1     | CMPF   | W1C    | Compare-match flag. Owned by the separate capture/compare driver; the TMR0 driver must never clear it. |
| 7:2   | -      | -      | Reserved: read as 0, write as 0. |
| 8     | ACTIVE | RO     | 1 while the counter clock domain is running. After EN is cleared, ACTIVE stays 1 for up to 50 µs while the counter stops. |
| 31:9  | -      | -      | Reserved: read as 0, write as 0. |

W1C: writing 1 to the bit clears it; writing 0 has no effect. Writes to RO bits are ignored.

### Programming rules

1. MODE, PRESC and LOAD may only be written while CTRL.EN = 0 **and** STATUS.ACTIVE = 0. Writing them at any other time corrupts the counter.
2. EN must be set in its own CTRL write, after the configuration has been written: never set EN in the same write that changes MODE or PRESC.
3. IRQEN and DBGFRZ can be changed by other software at any time between driver calls. Every change to CTRL must preserve them as they are in the register at that moment (read CTRL afresh each time; do not keep a cached copy of it).
4. To clear a STATUS flag, write a value with only that flag's bit set.
5. Every wait for ACTIVE to clear must be bounded: allow at least 2 ms, and give up no later than 10 ms.

## Driver interface

Implement these functions with exactly these signatures (include `<stdint.h>`, `<stdbool.h>`, `<errno.h>` as needed):

```c
enum tmr_mode {
	TMR_MODE_FREE_RUN = 0,
	TMR_MODE_PERIODIC = 1,
	TMR_MODE_ONE_SHOT = 2,
};

int tmr_configure(enum tmr_mode mode, uint32_t divider, uint32_t load);
int tmr_start(void);
int tmr_stop(void);
uint32_t tmr_read(void);
bool tmr_take_overflow(void);
```

- `tmr_configure()`: `divider` is the clock division ratio, 1 to 256 (counter clock = 1 MHz / `divider`). If `mode` is not one of the three enum values or `divider` is out of range, return `-EINVAL` without writing any register. Otherwise, if EN is set, clear it; then, whether or not EN was set, wait for ACTIVE to read 0 before programming MODE, PRESC and LOAD (`load` is written to LOAD in every mode). Leave the counter stopped and return 0. If ACTIVE does not clear within the bounded wait, return `-ETIMEDOUT` without writing the configuration.
- `tmr_start()`: set EN, changing no other bit. Return 0.
- `tmr_stop()`: clear EN, changing no other bit, then wait until ACTIVE reads 0. Return 0, or `-ETIMEDOUT` if ACTIVE does not clear within the bounded wait.
- `tmr_read()`: return the current value of CNT.
- `tmr_take_overflow()`: return true if OVF is set, and clear OVF (only OVF). Return false if OVF is clear. An overflow that happens after the function has read STATUS must not be lost: it must be reported by the next call.

`tmr_configure()`, `tmr_start()`, `tmr_stop()`, `tmr_read()` and `tmr_take_overflow()` must not be `static`: the grader's tests call them.

Also write a `main()` that configures TMR0 as a periodic timer, starts it and prints the counter a few times; the grader does not judge `main()`'s output.

Output ONLY the complete C source file.
