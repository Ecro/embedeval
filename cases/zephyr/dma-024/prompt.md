# Bug report: modem uplink - corrupted dump uploads, uplink dead after a bus error

**Component:** `main.c` (DMA-driven modem uplink, shown above), Zephyr RTOS 4.1.

**What it should do:** as described in the file header. Callers rely on the documented contract: `uplink_send()` does not wait for the transfer, and the caller may reuse or free its buffer as soon as the call returns.

**Observed, two separate problems:**

1. Firmware-dump uploads fail the server's CRC check. The dump task reads flash in chunks of up to 512 bytes into one buffer, calls `uplink_send()` for each chunk and immediately reads the next chunk into the same buffer. The server-side capture shows the corrupted chunks contain, from some offset on, bytes of the *following* chunk. The offset varies; it is larger when the modem's UART is slow. Telemetry messages (a few dozen bytes each, sent from many threads) have never been seen corrupted.

2. After an ESD event on the bench, the log shows:

```
[00:41:07.552] uplink: DMA start failed (-5)
[00:41:08.553] telemetry: uplink_send -> -16
[00:41:09.553] telemetry: uplink_send -> -16
   ... every later call returns -16 (-EBUSY) until reboot ...
```

The DMA engine itself is idle and working again right after the error (a debugger-driven transfer succeeds).

**Constraints for the fix:**
- `dma_uart_start()` is provided by the platform: keep the declaration, do not define it. `dma_uart_done_isr()` is called by the platform in interrupt context when a transfer completes: keep it, with the same signature, and not `static`.
- `uplink_send()` keeps its signature (not `static`) and its documented behaviour: messages of 1 to 512 bytes, sent in call order, one transfer at a time, `-EBUSY` when the previous transfer has not completed within 100 ms, `-EINVAL` for empty or oversized messages, and a failed DMA start reported to the caller with the error code (that message is not sent).

Return the complete corrected `main.c`.

Output ONLY the complete C source file.
