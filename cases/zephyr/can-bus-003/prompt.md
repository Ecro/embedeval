Implement the sending side of ISO 15765-2 (ISO-TP) over classic CAN by hand, in C for Zephyr RTOS 4.1. Do not use Zephyr's ISO-TP subsystem (`zephyr/canbus/isotp.h`): build and parse the frames yourself with the CAN driver API. Do not define `main()`.

Bus setup:
- The CAN controller is `DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus))`. The platform has already configured and started it: do not change its mode or timing, and do not start or stop it.
- Normal addressing with standard 11-bit identifiers. Every frame you send (Single Frame, First Frame, Consecutive Frame) uses identifier 0x7E0. The receiver's Flow Control frames arrive with identifier 0x7E8. Frames with any other identifier are not for you.
- Classic CAN only: every frame you send has a DLC of 8, and bytes not used by the protocol are padded with 0xCC.

Interface (exactly these signatures; both must not be `static`: the grader's tests call them):
- `int isotp_init(void);` prepares reception of Flow Control frames. It is called once, before any transfer. Returns 0 on success or a negative errno value.
- `int isotp_send(const uint8_t *data, size_t len);` sends one message and returns when the transfer has completed or failed. It is called from a thread, never from two threads at once.

Requirements:
1. Messages of 1 to 7 bytes are sent as a Single Frame; 8 to 4095 bytes as a First Frame followed by Consecutive Frames, following ISO 15765-2 for frame formats, sequence numbers and the receiver's Flow Control: block size, STmin (all values, including the 100-900 microsecond range and the reserved values), and the flow statuses ContinueToSend, Wait and Overflow.
2. Send each Consecutive Frame as soon as the separation time allows; do not add extra delay.
3. `len` of 0 or above 4095: return -EINVAL without sending anything.
4. N_Bs = 1000 ms: whenever you are waiting for a Flow Control frame (after the First Frame, after the last Consecutive Frame of a block, or after a Wait), stop the transfer and return -ETIMEDOUT if none arrives within 1000 ms.
5. Accept at most 3 consecutive Flow Control frames with status Wait while waiting for one Flow Control; when a 4th Wait arrives, abort and return -EBUSY.
6. Flow status Overflow: abort and return -EOVERFLOW. A reserved (invalid) flow status: abort and return -EPROTO.
7. Ignore frames on 0x7E8 that are not Flow Control frames, and ignore Flow Control frames that arrive while you are not waiting for one (for example a duplicate received while Consecutive Frames are being sent, or one left over from an earlier transfer).
8. After an abort, send nothing more for that message. Return 0 once the last frame of the message has been sent.
9. The CAN receive callback runs in interrupt context on real hardware: it must not block; it hands Flow Control information to the sending thread. The sending thread must wait for Flow Control by blocking on a kernel object (with a timeout), not by busy-polling.

Output ONLY the complete C source file.
