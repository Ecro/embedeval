You are adding one module to an existing Zephyr RTOS 4.1 firmware project for a two-port frame switch. The project's other files are shown above: `netbuf.h`/`netbuf.c` (the frame buffer pool) and `link.h`/`link.c` (the link layer of ports 0 and 1). They are compiled into the same application. Do not copy, modify or redefine anything they define, and do not add frame storage of your own: frames live in netbufs. Use their APIs as documented in their comments, including the ownership and calling-context rules. `phy_tx()` and the `link_phy_*()` functions belong to the board's PHY driver, which the platform provides: do not define them.

## Task: a frame relay between port 0 and port 1

Write `main.c` with a relay that sends every frame received on one port out of the other port:

- Byte 0 of every frame is a hop limit. The relay forwards a frame with byte 0 decremented by one and every other byte unchanged (same length). A frame that arrives with a hop limit of 0 or 1, or with length 0, is not forwarded.
- Frames received on a port are sent on the other port in the order they arrived.
- The PHY can deliver a burst of up to 6 frames back to back on a port before any thread gets to run. The relay must not lose any frame of such a burst. (Frames the link layer itself drops because the pool is empty are not the relay's loss.)
- If the destination port's TX queue is full, the relay waits about 1 ms and tries again, until the frame is accepted. Frames are never dropped because the TX queue was full.
- If the destination port is down, the frame is dropped.
- Every frame the relay received but did not forward (hop limit, empty, port down, or no room in the relay itself for a burst longer than the 6 frames above) counts as dropped.

Interface (exact signatures):

```c
int relay_init(void);
void relay_get_stats(uint32_t *forwarded, uint32_t *dropped);
```

- `relay_init()` sets the relay up (callbacks, and any thread it needs) and returns 0. It is called once, before any frame arrives.
- `relay_get_stats()` reports, since start-up, the number of frames handed to `link_send()` successfully (`forwarded`) and the number dropped as defined above.

`relay_init()` and `relay_get_stats()` must not be `static`: the grader's tests call them. The grader drives the PHY driver side itself.

Also write a `main()` that calls `relay_init()`; the grader does not judge `main()`'s output.

Output ONLY the complete C source file.
