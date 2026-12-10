# Bug report: LNK link driver - send timeouts and lost/duplicated frames

**Component:** `main.c` (LNK serial link controller driver, shown above, register map in its header), Zephyr RTOS 4.1.

**What it should do:** `lnk_send()` transmits one frame and returns 0 once it has gone out (`-ETIMEDOUT` if the controller does not report completion within 10 ms); every received frame is delivered once, in arrival order, through `lnk_recv()`.

**Observed in a 24-hour soak test** against a peer that echoes and also sends its own traffic, frames carrying a sequence number:

1. `lnk_send()` returns `-ETIMEDOUT` about once in every few thousand frames, but only while frames are being received at the same time. The logic analyser shows each of these frames transmitted completely and on time.

2. When the peer sends several frames back to back, the receive log shows a gap followed by a duplicate:

```
rx seq 0x0041
rx seq 0x0043
rx seq 0x0044
rx seq 0x0044
rx seq 0x0045
```

   Frames that arrive one at a time are always fine.

3. Rarely, a frame the peer sent while we were transmitting is missing altogether, with no duplicate; the peer's retransmission counter confirms it was sent.

**Constraints for the fix:**
- `hw_read32()` and `hw_write32()` are provided by the platform: keep the declarations, do not define them; access the controller only through them.
- `lnk_isr()` is called by the platform while the interrupt line is asserted; `lnk_init()`, `lnk_send()` and `lnk_recv()` are called by the rest of the firmware. Keep all four with the same signatures and not `static`.
- Keep the documented behaviour: `lnk_init()` clears stale flags and enables the controller and both interrupts; `lnk_send()` waits for the frame to be sent with the 10 ms timeout; frames are delivered in order.

Return the complete corrected `main.c`.

Output ONLY the complete C source file.
