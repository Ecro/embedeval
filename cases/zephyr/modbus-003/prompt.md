Write a Zephyr RTOS 4.1 application (one C file) containing the receive-side
frame delimiter of a Modbus RTU node. Follow the Modbus over Serial Line
Specification and Implementation Guide V1.02: it defines the RTU character
format, the t1.5 and t3.5 silent intervals (including their values at high baud
rates) and the RTU transmission state diagram that this receiver implements.
Do not use the Zephyr Modbus subsystem, kernel timers or the UART API: the
receiver is driven entirely by the calls below, with explicit timestamps, so it
behaves the same on any target.

Implement:

1. `int mb_rtu_timing(uint32_t baud, uint32_t *t15_us, uint32_t *t35_us);`
   Stores the inter-character timeout t1.5 and the inter-frame delay t3.5 for
   `baud` in microseconds, rounded **up** to a whole microsecond, and returns 0.
   Returns `-EINVAL` (and stores nothing) when `baud` is 0.

2. `void mb_rx_init(uint32_t baud, uint32_t now_us);`
   (Re)starts the receiver at time `now_us` with the timing of `baud` (never 0),
   as at power-up: the receiver enters the state diagram's initial state. Any
   partly received frame is forgotten.

3. `void mb_rx_byte(uint8_t byte, uint32_t t_us);`
   Called once per received character, in order, with the time `t_us` at which it
   was received.

4. `void mb_rx_tick(uint32_t now_us);`
   Called from time to time with the current time when no character is arriving
   (like a periodic timer).

When the receiver has a complete frame it calls
`void mb_rx_frame_ready(const uint8_t *frame, size_t len);`
exactly once for that frame. The platform (the grader) provides
`mb_rx_frame_ready()`; your file must declare it but must not define it.

Rules:
- Timestamps come from a free-running 32-bit microsecond counter that wraps
  around; every call's time is the same as or later than the previous call's.
- The silent interval between two characters is the difference between their
  timestamps. Use your rounded t1.5 and t3.5 for every comparison: a silent
  interval longer than t1.5 between two characters of a frame breaks the frame,
  and a silent interval of at least t3.5 ends a frame.
- A frame ends when t3.5 of silence has passed since its last character: report
  it from the `mb_rx_tick()` call that first sees this, or from the
  `mb_rx_byte()` call whose character arrives after that much silence (report
  the finished frame before handling the new character, which starts the next
  frame).
- Deliver only frames that were received intact by the spec's state diagram;
  discard the others whole, without delivering any part of them. Discard a frame
  longer than the maximum RTU frame size too.
- The receiver does not check CRC or address; it delivers every intact frame of
  1 to the maximum number of bytes.

`main()` may be a short demo; the grader calls the functions above directly.
`mb_rtu_timing()`, `mb_rx_init()`, `mb_rx_byte()` and `mb_rx_tick()` must not
be `static`: the grader's tests call them.

Output ONLY the complete C source file.
