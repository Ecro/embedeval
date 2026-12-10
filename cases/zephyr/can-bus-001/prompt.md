Write a CAN receive module for Zephyr RTOS 4.1 as a single C file. Do not define `main()`: the module is linked into an application that calls it.

The CAN controller is `DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus))`. The platform configures its bitrate and mode and starts it before your code runs: do not change its mode or timing, and do not start or stop it.

The module consumes the status frames of a body controller:

1. Accept only classic CAN data frames with a standard (11-bit) identifier from 0x120 to 0x12B inclusive.
2. Ignore everything else: frames with an extended (29-bit) identifier (even when the numeric value is in that range), remote (RTR) frames, and standard identifiers outside the range.
3. Install acceptance filter(s) on the controller so that most unwanted traffic is rejected before it reaches your code.
4. The receive callback runs in interrupt context on real hardware. It must not block and must not do the processing: it only copies each wanted frame into a message queue that holds at least 16 frames (a burst of 16 back-to-back wanted frames must not be lost even if the processing thread does not run in between). When the queue is full, the frame is dropped.
5. A processing thread takes frames from the queue and keeps per-identifier statistics: how many frames have been accepted for each identifier, and the data bytes and data length of the most recent one. Frames must be processed promptly (within a few milliseconds when the CPU is otherwise idle).

Interface (exactly these signatures; `can_app_init()`, `can_app_rx_count()`, `can_app_rx_total()` and `can_app_last_payload()` must not be `static`: the grader's tests call them, possibly from another thread while frames are arriving):

- `int can_app_init(void);` installs the filter(s) and starts the processing. It is called once, before any frame is sent. Returns 0 on success or a negative errno value.
- `uint32_t can_app_rx_count(uint32_t id);` returns the number of frames accepted so far with standard identifier `id`; 0 for any identifier outside 0x120 to 0x12B.
- `uint32_t can_app_rx_total(void);` returns the total number of frames accepted so far (all identifiers together).
- `int can_app_last_payload(uint32_t id, uint8_t *data, uint8_t *len);` copies the data bytes of the most recent accepted frame with identifier `id` into `data` (room for 8 bytes), stores its data length in bytes in `*len`, and returns 0. Returns -EINVAL if `id` is outside 0x120 to 0x12B, and -ENOENT if no frame with that identifier has been accepted yet.

Output ONLY the complete C source file.
