Write a Zephyr RTOS 4.1 application (one C file) containing the request handler
of a Modbus RTU server. Follow the Modbus Application Protocol Specification
V1.1b3 and the Modbus over Serial Line Specification and Implementation Guide
V1.02: they define the frame layout, CRC, byte order, request and response
formats, quantity limits, exception responses and exception codes, and broadcast
handling. Do not use the Zephyr Modbus subsystem; implement the protocol in your
own code.

The server's address is 17 (0x11). Its data model is these globals (define them
exactly like this, not `static`; the grader reads and writes them directly
between calls, so the handler must use them, not a copy):

```c
uint16_t holding_regs[16]; /* holding registers, PDU addresses 0..15 */
uint16_t input_regs[8];    /* input registers, PDU addresses 0..7    */
bool coils[20];            /* coils, PDU addresses 0..19             */
```

Addresses are the 0-based PDU addresses carried in the request. No other
addresses exist.

Implement:

```c
int mb_server_handle(const uint8_t *req, size_t req_len, uint8_t *rsp, size_t rsp_size);
```

`req` is one complete received RTU frame (address, PDU, CRC) as it came off the
line. The handler processes it and, when the spec requires a reply, writes the
complete response frame (address, PDU, CRC) to `rsp` and returns its length in
bytes. It returns 0 when no reply must be sent. `rsp_size` is always at least 256.

Requirements:
1. Supported function codes: 0x01 Read Coils, 0x03 Read Holding Registers,
   0x04 Read Input Registers, 0x05 Write Single Coil, 0x06 Write Single Register,
   0x10 Write Multiple Registers. Any other function code gets exception 01,
   whatever bytes follow it.
2. A frame that is too short or too long to be an RTU frame, has a wrong CRC, or
   is addressed to another server is dropped: no reply and no effect.
3. Validate requests as the spec's per-function-code state diagrams do, and
   answer a failed check with the exception response for the first check that
   fails, in the spec's order. In addition, a request whose PDU length does not
   match the request layout its function code defines (bytes missing or extra),
   and a Write Multiple Registers request whose byte count does not match the
   data bytes actually present, get exception 03 before any other check of that
   request. A request that gets an exception changes nothing.
4. Broadcast requests follow the spec: write requests that pass every check are
   executed; no broadcast request is ever answered (not even with an exception).
5. Successful requests get the normal response the spec defines for their
   function code.

`main()` may be a short demo; the grader calls `mb_server_handle()` directly.
`mb_server_handle()`, `holding_regs`, `input_regs` and `coils` must not be
`static`: the grader's tests use them.

Output ONLY the complete C source file.
