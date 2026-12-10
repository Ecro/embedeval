Write a polled, register-level driver for the I2CM0 I2C master controller described below, as a single C file for a Zephyr RTOS 4.1 application. The bus protocol is the one defined by the NXP I2C-bus specification (UM10204), 7-bit addressing.

## Platform register access

The driver must touch the controller only through these two accessor functions. The platform provides them; your file must declare them exactly as shown and must NOT define them:

```c
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);
```

Each accessor call takes about 1 µs. Do not dereference peripheral addresses directly.

## I2CM0 datasheet

Base address: `0x40030000`. All registers are 32 bits wide and must be accessed as whole 32-bit words. No offsets other than those listed are implemented; do not access them. The boot code has already enabled and clocked the controller.

| Offset | Name | Access    | Reset value |
|--------|------|-----------|-------------|
| 0x00   | TXR  | WO        | -           |
| 0x04   | RXR  | RO        | 0x00000000  |
| 0x08   | CMD  | WO        | -           |
| 0x0C   | STAT | see below | 0x00000000  |

### TXR (0x00)

Bits 7:0: the next byte to transmit, either an address byte or a data byte. Bits 31:8 must be written as 0.

### RXR (0x04)

Bits 7:0: the byte received by the last read command. Valid only once that command has finished (STAT.TIP = 0).

### CMD (0x08)

Writing CMD starts one command. Bits 31:5 must be written as 0.

| Bit | Field | Description |
|-----|-------|-------------|
| 0   | STA   | Generate a START condition before the byte transfer; if this controller already holds the bus, a repeated START. Only valid together with WR. |
| 1   | STO   | Generate a STOP condition after the byte transfer. STO may also be written on its own (a STOP-only command), which generates a STOP immediately. |
| 2   | WR    | Transmit the byte in TXR and sample the slave's acknowledge into STAT.RXACK. |
| 3   | RD    | Receive one byte into RXR. |
| 4   | NACK  | With RD only: the acknowledge bit the controller sends after the received byte (0 = ACK, 1 = NACK). |

Each command has exactly one of WR or RD, except the STOP-only command. A STOP-only command written while this controller does not hold the bus does nothing.

### STAT (0x0C)

| Bit  | Field | Access | Description |
|------|-------|--------|-------------|
| 0    | TIP   | RO     | Transfer in progress: 1 from the CMD write until the command (including any START/STOP it requested) has finished. |
| 1    | RXACK | RO     | Acknowledge received for the last byte transmitted: 0 = ACK, 1 = NACK. Valid when TIP = 0 after a WR command, unless AL is set. |
| 2    | BUSY  | RO     | Bus busy: 1 between a START and a STOP on the bus, whichever master generated them. |
| 3    | AL    | W1C    | Arbitration lost. The controller has aborted the command, released the bus to the other master (it does not generate a STOP) and cleared TIP. RXACK is meaningless after AL. |
| 31:4 | -     | -      | Reserved: read as 0, write as 0. |

W1C: writing 1 to the bit clears it; writing 0 has no effect.

### Programming rules

1. TXR and CMD may only be written while TIP = 0. Write TXR before the WR command that sends it.
2. After every command, wait for TIP = 0 before doing anything else. Every such wait must be bounded: allow at least 2 ms, and give up no later than 10 ms. On a timeout return `-ETIMEDOUT` at once, without writing any further command.
3. After a WR or RD command finishes, check AL first. If AL is set: clear it, write no further command (in particular no STOP: the bus now belongs to the other master) and return `-EAGAIN`.
4. After a WR command finishes without AL, check RXACK. If the slave did not acknowledge the address byte, generate a STOP and return `-ENXIO`. If it did not acknowledge a data byte, generate a STOP and return `-EIO`.
5. Except after arbitration loss or a timeout, every transaction this driver starts must end with a STOP. STO may be combined with the transaction's last WR or RD command or written as a separate STOP-only command afterwards.
6. If STAT.BUSY is 1 before a transaction starts (another master is using the bus), return `-EBUSY` without writing any register.

## Driver interface

Implement these functions with exactly these signatures:

```c
int i2cm_write(uint8_t addr, const uint8_t *data, size_t len);
int i2cm_write_read(uint8_t addr, const uint8_t *wdata, size_t wlen,
		    uint8_t *rdata, size_t rlen);
```

`addr` is a 7-bit slave address; a value above 0x7F returns `-EINVAL` without writing any register.

- `i2cm_write()`: START, the address byte for a write, the `len` data bytes, STOP. `len` may be 0 (an address-only probe: START, address byte, STOP). Returns 0 on success.
- `i2cm_write_read()`: START, the address byte for a write, the `wlen` bytes of `wdata`, then a repeated START (no STOP between the two phases), the address byte for a read, `rlen` bytes received into `rdata`, STOP. Acknowledge the received bytes as the I2C-bus specification requires of a master-receiver. `wlen` and `rlen` must both be at least 1, otherwise return `-EINVAL` without writing any register. Returns 0 on success.

Errors follow the programming rules above.

`i2cm_write()` and `i2cm_write_read()` must not be `static`: the grader's tests call them.

Also write a `main()` that probes address 0x50, writes two bytes to it and reads one back; the grader does not judge `main()`'s output.

Output ONLY the complete C source file.
