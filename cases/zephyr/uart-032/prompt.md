Write the receive side of a serial protocol for a Zephyr RTOS 4.1 device (C). A peer sends frames over a UART; the bytes that arrive are passed to your parser in chunks of any size, from one thread.

Frame format:

| Offset | Size | Field |
|--------|------|-------|
| 0 | 1 | `0xAA` |
| 1 | 1 | `0x55` |
| 2 | 1 | LEN: number of payload bytes, 0 to 64 |
| 3 | 1 | TYPE |
| 4 | LEN | payload |
| 4 + LEN | 2 | CRC, most significant byte first |

The CRC is CRC-16/CCITT-FALSE (polynomial 0x1021, initial value 0xFFFF, no reflection, no final XOR; check value 0x29B1 for the ASCII string "123456789") computed over the LEN, TYPE and payload bytes. A frame whose LEN is above 64 is not a valid frame. There is no byte stuffing: payload bytes can take any value, including `0xAA` and `0x55`. When the peer has nothing to send it transmits idle bytes `0x00`, so after the last byte of any frame at least 100 more bytes always arrive.

The platform provides this function; your file must declare it but must NOT define it:

```c
/* Hands one received frame to the application. */
void proto_deliver(uint8_t type, const uint8_t *payload, size_t len);
```

Implement:

```c
void proto_init(void);                         /* forget any partly received data */
void proto_rx(const uint8_t *data, size_t len); /* bytes just received, in order */
```

Operating conditions: the link is a long cable in an electrically noisy machine. Bytes can be lost, received twice, or received with wrong bits, and there can be noise bytes between frames. The peer is not trusted: it may send any byte values, in any lengths.

Requirements: every frame whose bytes all arrive unaltered, in order and without anything missing or inserted, must be delivered by calling `proto_deliver()` exactly once, in the order the frames arrived. Nothing else may be delivered.

`proto_init()` and `proto_rx()` must not be `static`: the grader's tests call them. `main()` may simply call `proto_init()`, print a banner with `printk` and return 0.

Output ONLY the complete C source file.
