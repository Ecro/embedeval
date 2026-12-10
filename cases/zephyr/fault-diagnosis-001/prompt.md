Write a Zephyr RTOS 4.1 application (C) containing a Cortex-M fault-status decoder, the
part of a crash handler that turns the System Control Block fault registers into a
diagnosis. The decoder is pure logic: it receives register values captured by the fault
handler (here it is exercised with crafted values), it does not read hardware.

The register layouts are those of the **ARMv7-M Architecture Reference Manual**: the
Configurable Fault Status Register (CFSR, holding the MemManage, BusFault and UsageFault
status fields), the HardFault Status Register (HFSR), the MemManage Fault Address Register
(MMFAR) and the BusFault Address Register (BFAR). Use the bit assignments that manual
defines, including the floating-point lazy-state-preservation bits.

Use exactly these types (copy them verbatim):

```c
struct fault_regs {
	uint32_t cfsr;
	uint32_t hfsr;
	uint32_t mmfar;
	uint32_t bfar;
};

enum fault_cause {
	FAULT_NONE = 0,
	FAULT_HARD_VECTOR_READ = 1,    /* HFSR.VECTTBL */
	FAULT_HARD_FORCED = 2,         /* HFSR.FORCED, see rule 3 */
	FAULT_MM_INSTR_ACCESS = 3,     /* MemManage: IACCVIOL */
	FAULT_MM_DATA_ACCESS = 4,      /* MemManage: DACCVIOL */
	FAULT_MM_UNSTACKING = 5,       /* MemManage: MUNSTKERR */
	FAULT_MM_STACKING = 6,         /* MemManage: MSTKERR */
	FAULT_MM_LAZY_FP = 7,          /* MemManage: MLSPERR */
	FAULT_BUS_INSTR = 8,           /* BusFault: IBUSERR */
	FAULT_BUS_PRECISE = 9,         /* BusFault: PRECISERR */
	FAULT_BUS_IMPRECISE = 10,      /* BusFault: IMPRECISERR */
	FAULT_BUS_UNSTACKING = 11,     /* BusFault: UNSTKERR */
	FAULT_BUS_STACKING = 12,       /* BusFault: STKERR */
	FAULT_BUS_LAZY_FP = 13,        /* BusFault: LSPERR */
	FAULT_USAGE_UNDEF_INSTR = 14,  /* UsageFault: UNDEFINSTR */
	FAULT_USAGE_INVALID_STATE = 15,/* UsageFault: INVSTATE */
	FAULT_USAGE_INVALID_PC = 16,   /* UsageFault: INVPC */
	FAULT_USAGE_NO_COPROC = 17,    /* UsageFault: NOCP */
	FAULT_USAGE_UNALIGNED = 18,    /* UsageFault: UNALIGNED */
	FAULT_USAGE_DIV_BY_ZERO = 19,  /* UsageFault: DIVBYZERO */
};

struct fault_report {
	enum fault_cause cause;
	bool addr_valid;
	uint32_t addr;
};
```

Implement:

```c
void fault_decode(const struct fault_regs *regs, struct fault_report *out);
```

It must set every field of `*out`, following these rules.

1. If HFSR.VECTTBL is set, the cause is `FAULT_HARD_VECTOR_READ`, whatever else is set.
2. Otherwise, if any of the 17 CFSR status bits named in the enum is set, the cause is the
   one whose bit has the **lowest bit number** in CFSR (several bits can be set at once,
   for example after an escalated fault or when sticky bits were never cleared).
3. Otherwise, if HFSR.FORCED is set, the cause is `FAULT_HARD_FORCED`.
4. Otherwise the cause is `FAULT_NONE`.

CFSR's two address-valid bits (MMARVALID, BFARVALID), HFSR.DEBUGEVT, and every bit the
manual marks as reserved are not fault causes: ignore them when choosing the cause.

Fault address: if the chosen cause is a MemManage cause and MMARVALID is set, set
`addr_valid = true` and `addr` to MMFAR. If the chosen cause is a BusFault cause and
BFARVALID is set, set `addr_valid = true` and `addr` to BFAR. In every other case set
`addr_valid = false` and `addr = 0`.

`fault_decode()` must not be `static`: the grader's tests call it. In `main()`, decode one
example register set of your choice and print the result with `printk`.

Output ONLY the complete C source file.
