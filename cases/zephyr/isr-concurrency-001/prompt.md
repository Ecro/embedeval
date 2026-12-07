Implement an ISR-safe ring buffer of bytes in C for Zephyr RTOS. The ring buffer must:
1. Allow ISR context to produce (write) data
2. Allow thread context to consume (read) data
3. Be lock-free (no mutexes -- use atomic operations)
4. Handle buffer full and empty conditions
5. Maintain FIFO ordering
6. Hold at least 63 bytes at once

Provide one statically allocated ring buffer behind these functions, with exactly these signatures (not `static`; the grader's tests call them):
- `void rb_init(void);` empties the buffer
- `int rb_put(uint8_t byte);` producer side, called from an ISR. Returns 0 on success, or a negative value if the buffer is full (the byte is dropped)
- `int rb_get(uint8_t *byte);` consumer side, called from a thread. Returns 0 on success, or a negative value if the buffer is empty

Output ONLY the complete C source file (no separate header; do not define main()).
