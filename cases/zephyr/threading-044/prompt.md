You are adding one module to an existing Zephyr RTOS 4.1 firmware project. The project's other files are shown above: `events.h`, `evbus.h`, `evbus.c`, `fstore.h` and `fstore.c`. They are compiled into the same application next to your `main.c`. Include their headers and use their APIs; do not copy, modify or redefine anything they define. `flash_hw_program()` is provided by the board support code: do not define it. Follow the conventions documented in the project files' comments.

## Task: alarm journal

Write `main.c`, an alarm journal that stores every `EV_ALARM` event published on the event bus in the flash record log (`fstore`).

- Each alarm becomes one fstore record of exactly 11 bytes: the tag `FSTORE_TAG_ALARM`, then the alarm's `code` (2 bytes), `value` (4 bytes) and `ts_ms` (4 bytes), in the byte order `fstore.h` prescribes. `ts_ms` is the timestamp carried by the event, not the time of the write.
- Records must appear in the log in the order the alarms were published. Other event types are not stored.
- Alarms come in bursts: up to 16 can be published back to back, from interrupt handlers or from threads, while the log is busy (a write is in progress, or another module holds the store). None of those 16 may be lost.
- RAM budget: the journal may buffer at most 32 alarms. When an alarm arrives and the buffer is full, drop that new alarm (keep the older ones) and count it.
- If appending a record fails, try again. Give up on a record only after 3 failed attempts in a row; then drop it, count it, and continue with the next alarm.
- The diagnostics module writes its own records to the same log from its own thread at any time.

## Interface

```c
int journal_init(void);
uint32_t journal_dropped(void);
```

- `journal_init()`: set up everything the journal needs (subscription, buffering, the context that writes to flash). It is called once, from a thread, before any alarm is published. Returns 0 on success.
- `journal_dropped()`: the total number of alarms dropped so far (buffer full, or 3 failed attempts).

`journal_init()` and `journal_dropped()` must not be `static`: the grader's tests call them.

Also write a `main()` that calls `journal_init()`. The grader calls `journal_init()` itself, once, and does not run `main()`.

Output ONLY the complete C source file.
