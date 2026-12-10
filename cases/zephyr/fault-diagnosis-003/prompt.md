Write a Zephyr RTOS 4.1 application (C) that keeps a crash record across a warm reset. The
fatal-error path calls `crash_record_save()` just before it resets the system; on the next
boot `crash_record_load()` reports the crash; once the application has run long enough to
be considered healthy it calls `crash_record_clear()`. Nothing else in the system keeps
the record: it lives only in RAM, so it must survive the reset in RAM.

Use exactly these definitions (copy them verbatim):

```c
#define CRASH_RECORD_MAGIC 0xC0DEFA17u

struct crash_record {
	uint32_t magic;       /* CRASH_RECORD_MAGIC when the record holds a crash */
	uint32_t reason;      /* fatal error reason code */
	uint32_t pc;          /* program counter at the fault */
	uint32_t crash_count; /* consecutive crashes, see below */
	uint32_t reported;    /* 0 until crash_record_load() has reported this crash */
	uint32_t checksum;    /* integrity check over magic, reason, pc, crash_count and reported */
};
```

Define the record as a global named exactly `crash_rec` of type `struct crash_record`, not
`static`, without an initialiser, and placed so that neither the startup code nor the C
runtime initialises or zeroes it at boot (after a power-on its contents are random).

Implement:

```c
void crash_record_save(uint32_t reason, uint32_t pc);
int crash_record_load(struct crash_record *out);
void crash_record_clear(void);
```

Rules:
1. The record is **valid** only if `magic == CRASH_RECORD_MAGIC` and `checksum` matches
   the checksum of the other five fields. You choose the checksum algorithm; it must detect
   any change confined to a single field of the record (any number of flipped bits within
   one 32-bit field, the checksum field included). Every function that modifies the record
   must leave it consistent.
2. `crash_record_save(reason, pc)`: if the record is valid, `crash_count` becomes the
   stored `crash_count + 1`; otherwise it becomes 1. Store `reason` and `pc`, set
   `reported` to 0, and make the record valid.
3. `crash_record_load(out)`: if the record is valid and `reported` is 0, copy it to
   `*out`, mark it reported (the record stays valid, so the crash count continues if the
   system crashes again), and return 1. In every other case (uninitialised, corrupted,
   cleared, or already reported) return 0. A crash is therefore reported exactly once,
   however many times `crash_record_load()` is called afterwards.
4. `crash_record_clear()`: invalidate the record, so that `crash_record_load()` returns 0
   and the next `crash_record_save()` starts counting at 1 again.
5. `main()`: call `crash_record_load()` once at boot and print the reason, PC and crash
   count of a reported crash with `printk` (or a line saying there was none).

`crash_rec`, `crash_record_save()`, `crash_record_load()` and `crash_record_clear()` must
not be `static`: the grader's tests use them, and simulate a reset by calling
`crash_record_load()` again.

Output ONLY the complete C source file.
