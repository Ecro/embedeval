# Bug report: UART output corrupted under load

**Component:** `main.c` (interrupt-driven UART transmit path, shown above), Zephyr RTOS 4.1.

**What it should do:** as described in the file header: `uart_tx_write()` queues a whole frame or rejects it with `-EAGAIN`; the TX-empty interrupt sends the queued bytes in order; every frame that was accepted goes out exactly once, intact, with nothing in between.

**Observed on the test bench** (protocol analyser on the TX line, firmware counters read over the debugger). Two different symptoms, both seen in the same soak test:

1. About one frame in a thousand is followed by a burst of bytes that belong to older frames: the frame itself is intact, then up to about a kilobyte of stale data comes out (sometimes the same old data several times) until the next frame is written, which then appears garbled. Over 40 captures, the total number of payload bytes the firmware had accepted since boot, counted up to the end of the good frame, was each time an exact multiple of 1024.

2. When the host holds CTS low for a few seconds (it does this while flushing its own log file), a block of output is sometimes missing after CTS returns: exactly 1024 consecutive bytes, made of complete frames, all of which `uart_tx_write()` had accepted with return value 0. The frames after the gap are fine.

**Constraints for the fix:**
- `uart_hw_put()` and `uart_hw_tx_irq_enable()` are provided by the platform: keep the declarations, do not define them.
- `uart_tx_write()` is called by producer threads and `uart_tx_isr()` by the platform's TX-empty interrupt, one call per byte the transmitter can take: keep both, with the same signatures, and not `static`.
- Keep the documented behaviour: whole frames or `-EAGAIN` (never a partial frame), `-EINVAL` for empty frames, byte order preserved, the interrupt switched off once there is nothing left to send. The ring must still be able to hold at least 1023 bytes while the host stalls the link.

Return the complete corrected `main.c`.

Output ONLY the complete C source file.
