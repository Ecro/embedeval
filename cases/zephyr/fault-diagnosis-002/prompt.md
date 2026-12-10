Write a Zephyr RTOS 4.1 application (C) containing the stack-unwinding step of a
post-mortem crash analyser for an ARMv7-M core with the Floating-point extension
(Cortex-M4F/M7 class). After a fault, the handler captured the EXC_RETURN value it was
entered with, the MSP and PSP values at handler entry (before the handler pushed anything),
and a copy of RAM. Your code works on that capture, not on live registers: it reads target
memory only through an accessor the platform provides.

Everything about the exception entry follows the **ARMv7-M Architecture Reference
Manual**: the EXC_RETURN encodings (and which values are reserved), the layout of the basic
and the extended (floating-point) exception stack frame, and how the stacked xPSR records
the 4-byte padding inserted to align the frame.

The platform provides this function; your file must declare it but must NOT define it:

```c
/* Reads the 32-bit word at target address addr from the captured RAM image.
 * Returns 0, or -EFAULT if addr is not 4-byte aligned or the word is not in
 * the capture. */
int target_read_u32(uint32_t addr, uint32_t *val);
```

Use exactly this struct (copy it verbatim):

```c
struct exc_frame {
	bool on_psp;         /* the frame is on the process stack */
	bool fp_frame;       /* extended frame holding floating-point state */
	bool from_thread;    /* the exception was taken from Thread mode */
	uint32_t frame_addr; /* target address of the stacked R0 */
	uint32_t r0, r1, r2, r3, r12;
	uint32_t lr;         /* stacked LR (R14) */
	uint32_t pc;         /* stacked return address, exactly as stacked */
	uint32_t xpsr;       /* stacked xPSR, exactly as stacked */
	uint32_t fpscr;      /* stacked FPSCR; 0 when fp_frame is false */
	uint32_t sp_before;  /* value the selected stack pointer had before the
	                        exception entry pushed the frame */
};
```

Implement:

```c
int exc_frame_unwind(uint32_t exc_return, uint32_t msp, uint32_t psp,
		     struct exc_frame *out);
```

Requirements:
1. If `exc_return` is not one of the EXC_RETURN values the architecture defines for an
   ARMv7-M core with the FP extension, return `-EINVAL`.
2. Use EXC_RETURN to choose the stack the frame was pushed to (`msp` or `psp`), the frame
   type, and the mode the exception was taken from. Read only the selected stack: the other
   stack pointer value may be garbage.
3. Fill every field of `*out` and return 0. `sp_before` accounts for the frame size of the
   frame type and for the alignment padding the stacked xPSR reports. The floating-point
   registers S0-S15 need not be extracted.
4. If `target_read_u32()` fails, return its error code unchanged (the contents of `*out`
   are then unspecified).

`exc_frame_unwind()` must not be `static`: the grader's tests call it. `main()` may simply
print a short banner with `printk` and return 0.

Output ONLY the complete C source file.
