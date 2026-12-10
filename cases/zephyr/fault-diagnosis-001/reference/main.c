/*
 * Cortex-M fault-status decoder (ARMv7-M ARM, B3.2.15 CFSR, B3.2.16 HFSR,
 * B3.2.17 MMFAR, B3.2.18 BFAR).
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/sys/util.h>
#include <stdbool.h>
#include <stdint.h>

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

/* MMFSR, CFSR[7:0] */
#define CFSR_IACCVIOL    BIT(0)
#define CFSR_DACCVIOL    BIT(1)
#define CFSR_MUNSTKERR   BIT(3)
#define CFSR_MSTKERR     BIT(4)
#define CFSR_MLSPERR     BIT(5)
#define CFSR_MMARVALID   BIT(7)
/* BFSR, CFSR[15:8] */
#define CFSR_IBUSERR     BIT(8)
#define CFSR_PRECISERR   BIT(9)
#define CFSR_IMPRECISERR BIT(10)
#define CFSR_UNSTKERR    BIT(11)
#define CFSR_STKERR      BIT(12)
#define CFSR_LSPERR      BIT(13)
#define CFSR_BFARVALID   BIT(15)
/* UFSR, CFSR[31:16] */
#define CFSR_UNDEFINSTR  BIT(16)
#define CFSR_INVSTATE    BIT(17)
#define CFSR_INVPC       BIT(18)
#define CFSR_NOCP        BIT(19)
#define CFSR_UNALIGNED   BIT(24)
#define CFSR_DIVBYZERO   BIT(25)

/* HFSR */
#define HFSR_VECTTBL     BIT(1)
#define HFSR_FORCED      BIT(30)

enum fault_class {
	CLASS_MEMMANAGE,
	CLASS_BUSFAULT,
	CLASS_USAGEFAULT,
};

struct cause_bit {
	uint32_t mask;
	enum fault_cause cause;
	enum fault_class cls;
};

/* Ordered by ascending CFSR bit number: the first match is the primary cause. */
static const struct cause_bit cause_table[] = {
	{ CFSR_IACCVIOL, FAULT_MM_INSTR_ACCESS, CLASS_MEMMANAGE },
	{ CFSR_DACCVIOL, FAULT_MM_DATA_ACCESS, CLASS_MEMMANAGE },
	{ CFSR_MUNSTKERR, FAULT_MM_UNSTACKING, CLASS_MEMMANAGE },
	{ CFSR_MSTKERR, FAULT_MM_STACKING, CLASS_MEMMANAGE },
	{ CFSR_MLSPERR, FAULT_MM_LAZY_FP, CLASS_MEMMANAGE },
	{ CFSR_IBUSERR, FAULT_BUS_INSTR, CLASS_BUSFAULT },
	{ CFSR_PRECISERR, FAULT_BUS_PRECISE, CLASS_BUSFAULT },
	{ CFSR_IMPRECISERR, FAULT_BUS_IMPRECISE, CLASS_BUSFAULT },
	{ CFSR_UNSTKERR, FAULT_BUS_UNSTACKING, CLASS_BUSFAULT },
	{ CFSR_STKERR, FAULT_BUS_STACKING, CLASS_BUSFAULT },
	{ CFSR_LSPERR, FAULT_BUS_LAZY_FP, CLASS_BUSFAULT },
	{ CFSR_UNDEFINSTR, FAULT_USAGE_UNDEF_INSTR, CLASS_USAGEFAULT },
	{ CFSR_INVSTATE, FAULT_USAGE_INVALID_STATE, CLASS_USAGEFAULT },
	{ CFSR_INVPC, FAULT_USAGE_INVALID_PC, CLASS_USAGEFAULT },
	{ CFSR_NOCP, FAULT_USAGE_NO_COPROC, CLASS_USAGEFAULT },
	{ CFSR_UNALIGNED, FAULT_USAGE_UNALIGNED, CLASS_USAGEFAULT },
	{ CFSR_DIVBYZERO, FAULT_USAGE_DIV_BY_ZERO, CLASS_USAGEFAULT },
};

void fault_decode(const struct fault_regs *regs, struct fault_report *out)
{
	out->cause = FAULT_NONE;
	out->addr_valid = false;
	out->addr = 0;

	if (regs->hfsr & HFSR_VECTTBL) {
		out->cause = FAULT_HARD_VECTOR_READ;
		return;
	}

	for (size_t i = 0; i < ARRAY_SIZE(cause_table); i++) {
		const struct cause_bit *c = &cause_table[i];

		if ((regs->cfsr & c->mask) == 0U) {
			continue;
		}
		out->cause = c->cause;
		if (c->cls == CLASS_MEMMANAGE && (regs->cfsr & CFSR_MMARVALID)) {
			out->addr_valid = true;
			out->addr = regs->mmfar;
		} else if (c->cls == CLASS_BUSFAULT && (regs->cfsr & CFSR_BFARVALID)) {
			out->addr_valid = true;
			out->addr = regs->bfar;
		}
		return;
	}

	if (regs->hfsr & HFSR_FORCED) {
		out->cause = FAULT_HARD_FORCED;
	}
}

int main(void)
{
	/* An escalated precise data bus error with a valid BFAR. */
	const struct fault_regs regs = {
		.cfsr = CFSR_PRECISERR | CFSR_BFARVALID,
		.hfsr = HFSR_FORCED,
		.mmfar = 0,
		.bfar = 0x40021000u,
	};
	struct fault_report rep;

	fault_decode(&regs, &rep);
	printk("fault cause %d, address %s 0x%08x\n", (int)rep.cause,
	       rep.addr_valid ? "valid" : "invalid", rep.addr);
	return 0;
}
