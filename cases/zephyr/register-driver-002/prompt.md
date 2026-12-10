Write a polled, register-level driver for the FUART0 serial peripheral described below, as a single C file for a Zephyr RTOS 4.1 application.

## Platform register access

The driver must touch the peripheral only through these two accessor functions. The platform provides them; your file must declare them exactly as shown and must NOT define them:

```c
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);
```

Each accessor call takes about 1 µs. Do not dereference peripheral addresses directly.

## FUART0 datasheet

Base address: `0x40020000`. All registers are 32 bits wide and must be accessed as whole 32-bit words. No offsets other than those listed are implemented; do not access them.

| Offset | Name   | Access    | Reset value |
|--------|--------|-----------|-------------|
| 0x00   | DATA   | see below | -           |
| 0x04   | STATUS | see below | 0x00000002  |
| 0x08   | CTRL   | RW        | 0x00000000  |

The transmitter has an 8-entry TX FIFO and the receiver a 16-entry RX FIFO. The line runs at 115200 baud: the transmitter takes one byte out of the TX FIFO about every 87 µs.

### DATA (0x00)

- **Write:** bits 7:0 are pushed into the TX FIFO. Bits 31:8 must be written as 0. A write while STATUS.TXFULL = 1 is discarded (the byte is lost). Writes while CTRL.TXEN = 0 are discarded.
- **Read:** pops one entry from the RX FIFO. Each entry carries one received byte together with that byte's error flags:

| Bits  | Field | Description |
|-------|-------|-------------|
| 7:0   | RXD   | Received byte. |
| 8     | PE    | Parity error detected on this byte. |
| 9     | FE    | Framing error (bad stop bit) detected on this byte. |
| 31:10 | -     | Read as 0. |

Reading DATA while STATUS.RXNE = 0 is a programming error (the value is undefined).

### STATUS (0x04)

| Bits | Field   | Access | Description |
|------|---------|--------|-------------|
| 0    | TXFULL  | RO     | 1 = TX FIFO full. |
| 1    | TXEMPTY | RO     | 1 = TX FIFO empty. |
| 2    | RXNE    | RO     | 1 = RX FIFO holds at least one entry. |
| 3    | OVR     | W1C    | RX overrun: a byte arrived while the RX FIFO was full and was lost. |
| 4    | BRKF    | W1C    | Line break detected. Owned by the line-monitoring code; this driver must never clear it. |
| 31:5 | -       | -      | Reserved: read as 0, write as 0. |

W1C: writing 1 to the bit clears it; writing 0 has no effect. Writes to RO bits are ignored.

### CTRL (0x08)

| Bits  | Field   | Description |
|-------|---------|-------------|
| 0     | TXEN    | Transmitter enable. |
| 1     | RXEN    | Receiver enable. |
| 15:2  | -       | Reserved: read as 0, must be written as 0. |
| 31:16 | BAUDDIV | Baud-rate divider, programmed by the boot code before the driver runs. Must be preserved. |

## Driver interface

Implement these functions with exactly these signatures:

```c
#define FUART_ERR_PARITY  0x01u
#define FUART_ERR_FRAMING 0x02u

int fuart_init(void);
int fuart_tx(const uint8_t *buf, size_t len);
int fuart_rx(uint8_t *buf, uint8_t *err, size_t max, bool *overrun);
```

- `fuart_init()`: set TXEN and RXEN without changing BAUDDIV. Return 0.
- `fuart_tx()`: put the `len` bytes of `buf` into the TX FIFO in order, writing DATA only while TXFULL = 0, and return 0 once the last byte has been written into the FIFO (do not wait for it to be transmitted). `len == 0` returns 0 without touching DATA. Time out only on lack of progress: if TXFULL stays 1 for 2 ms in a row (the FIFO accepts no new byte for 2 ms), stop and return `-ETIMEDOUT`; bytes already written stay queued. A long buffer whose FIFO keeps draining must never time out, however long the whole transfer takes. The no-progress wait must allow at least 2 ms and give up no later than 10 ms.
- `fuart_rx()`: drain the RX FIFO until it is empty or `max` bytes have been stored, whichever comes first; entries beyond `max` must stay in the FIFO for the next call. Store byte `i` in `buf[i]` and its error flags in `err[i]`: `FUART_ERR_PARITY` if PE was set for that byte, `FUART_ERR_FRAMING` if FE was set, both OR-ed together if both were set, 0 otherwise. Return the number of bytes stored. Then report the overrun flag: if OVR is set, clear it (and nothing else) and set `*overrun = true`; otherwise set `*overrun = false`. Do not wait for data: if the FIFO is empty, return 0.

`fuart_init()`, `fuart_tx()` and `fuart_rx()` must not be `static`: the grader's tests call them.

Also write a `main()` that initialises FUART0, sends a greeting and then echoes received bytes; the grader does not judge `main()`'s output.

Output ONLY the complete C source file.
