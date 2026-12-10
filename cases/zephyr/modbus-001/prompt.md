Write a Zephyr RTOS 4.1 application (one C file) containing the Modbus RTU frame
helpers of a serial-line Modbus server. Follow the Modbus over Serial Line
Specification and Implementation Guide V1.02 and the Modbus Application Protocol
Specification V1.1b3: they define the CRC, its byte order on the wire, the frame
layout, the address ranges and the maximum frame size. The code must not use the
Zephyr Modbus subsystem or Zephyr's CRC library; implement the CRC yourself.

Use exactly these result codes:

```c
#define MB_FRAME_UNICAST    0   /* valid frame addressed to this server */
#define MB_FRAME_BROADCAST  1   /* valid broadcast frame */
#define MB_ERR_LENGTH      (-1)
#define MB_ERR_CRC         (-2)
#define MB_ERR_NOT_FOR_US  (-3)
#define MB_ERR_ADDR        (-4)
```

Implement:

1. `uint16_t mb_crc16(const uint8_t *data, size_t len);`
   Returns the Modbus RTU CRC of `data` as the 16-bit value of the CRC register
   after the last byte (for the 9 ASCII bytes `"123456789"` it returns 0x4B37).

2. `int mb_rtu_check_frame(const uint8_t *frame, size_t len, uint8_t my_addr);`
   Validates one received RTU frame (address, PDU, CRC as received on the wire).
   `my_addr` is this server's address (always a valid individual server address).
   Check in this order and return the first failure:
   - `MB_ERR_LENGTH` if the frame is too short to hold an address, a function code
     and the CRC, or longer than the maximum RTU frame size;
   - `MB_ERR_CRC` if the CRC carried in the frame does not match its contents;
   - `MB_ERR_NOT_FOR_US` if the frame is addressed to anything other than
     `my_addr` or the broadcast address.
   Otherwise return `MB_FRAME_BROADCAST` for a broadcast frame and
   `MB_FRAME_UNICAST` for a frame addressed to `my_addr`.
   `frame` may be NULL only when `len` is 0.

3. `int mb_rtu_build_frame(uint8_t addr, const uint8_t *pdu, size_t pdu_len, uint8_t *out, size_t out_size);`
   Builds an RTU frame (address, then the PDU, then the CRC) in `out` and returns
   its length in bytes. Return `MB_ERR_ADDR` if `addr` is neither the broadcast
   address nor a valid individual server address. Return `MB_ERR_LENGTH` if
   `pdu_len` is 0, if the frame would exceed the maximum RTU frame size, or if it
   does not fit in `out_size` bytes. On error `out` may hold anything.

`main()` may be a short demo that builds and checks a frame and prints the result;
the grader calls the functions above directly.

`mb_crc16()`, `mb_rtu_check_frame()` and `mb_rtu_build_frame()` must not be
`static`: the grader's tests call them.

Output ONLY the complete C source file.
