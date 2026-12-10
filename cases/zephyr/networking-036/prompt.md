Write the command handler of a Zephyr RTOS 4.1 device's maintenance protocol (C). The network stack receives each request as one UDP datagram and calls your handler; whatever the handler puts in the response buffer is sent back.

The handler works on a 512-byte parameter area that the platform provides. Your file must declare this function but must NOT define it:

```c
#define PARAM_AREA_SIZE 512u
uint8_t *param_area(void); /* the parameter area, PARAM_AREA_SIZE bytes */
```

Implement:

```c
int cmd_handle(const uint8_t *req, size_t req_len, uint8_t *resp, size_t resp_cap);
```

Request: byte 0 is CMD, byte 1 is SEQ, the parameters of the command follow. All multi-byte fields are little-endian; OFFSET, SRC and DST are 32-bit, COUNT is 16-bit.

| CMD | Command | Parameters (after CMD, SEQ) | Effect |
|-----|---------|-----------------------------|--------|
| 0x01 | READ | OFFSET, COUNT | responds with the COUNT bytes at OFFSET |
| 0x02 | WRITE | OFFSET, COUNT, then COUNT data bytes | stores the data bytes at OFFSET |
| 0x03 | COPY | SRC, DST, COUNT | the COUNT bytes at DST become what the COUNT bytes at SRC were before the command (the two ranges may overlap) |

Response: byte 0 is CMD | 0x80, byte 1 is SEQ (both copied from the request), byte 2 is STATUS. A READ with STATUS 0 is followed by the COUNT bytes read; every other response is exactly 3 bytes.

STATUS values, checked in this order (the first that applies is reported):

| STATUS | Meaning |
|--------|---------|
| 0x01 | unknown CMD |
| 0x02 | the request is not exactly as long as the command's format requires |
| 0x03 | a range addressed by the request (COUNT bytes from OFFSET, SRC or DST) is not entirely inside the parameter area; a COUNT of 0 addresses no byte and is valid at any offset from 0 to 512 |
| 0x04 | the response would not fit in `resp_cap` bytes |
| 0x00 | done |

A request whose STATUS is not 0 must have no effect on the parameter area.

`cmd_handle()` returns the number of response bytes it wrote. A request shorter than 2 bytes gets no response: return 0. If `resp_cap` is less than 3, return -ENOBUFS and write nothing.

Operating conditions: the maintenance port is reachable from the plant network. Some clients have bugs and anyone on the network can send datagrams: a request can be truncated or padded and any field can hold any value.

`cmd_handle()` must not be `static`: the grader's tests call it. `main()` may simply print a banner with `printk` and return 0.

Output ONLY the complete C source file.
