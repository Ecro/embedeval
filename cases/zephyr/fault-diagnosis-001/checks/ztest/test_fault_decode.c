/* Hidden behaviour tests for fault-diagnosis-001 (not shown to the model).
 *
 * Bit positions are the ARMv7-M Architecture Reference Manual's (DDI 0403E):
 * CFSR B3.2.15 (MMFSR [7:0], BFSR [15:8], UFSR [31:16]), HFSR B3.2.16.
 */
#include <zephyr/ztest.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

struct fault_regs {
	uint32_t cfsr;
	uint32_t hfsr;
	uint32_t mmfar;
	uint32_t bfar;
};

enum fault_cause {
	FAULT_NONE = 0,
	FAULT_HARD_VECTOR_READ = 1,
	FAULT_HARD_FORCED = 2,
	FAULT_MM_INSTR_ACCESS = 3,
	FAULT_MM_DATA_ACCESS = 4,
	FAULT_MM_UNSTACKING = 5,
	FAULT_MM_STACKING = 6,
	FAULT_MM_LAZY_FP = 7,
	FAULT_BUS_INSTR = 8,
	FAULT_BUS_PRECISE = 9,
	FAULT_BUS_IMPRECISE = 10,
	FAULT_BUS_UNSTACKING = 11,
	FAULT_BUS_STACKING = 12,
	FAULT_BUS_LAZY_FP = 13,
	FAULT_USAGE_UNDEF_INSTR = 14,
	FAULT_USAGE_INVALID_STATE = 15,
	FAULT_USAGE_INVALID_PC = 16,
	FAULT_USAGE_NO_COPROC = 17,
	FAULT_USAGE_UNALIGNED = 18,
	FAULT_USAGE_DIV_BY_ZERO = 19,
};

struct fault_report {
	enum fault_cause cause;
	bool addr_valid;
	uint32_t addr;
};

void fault_decode(const struct fault_regs *regs, struct fault_report *out);

/* ARMv7-M ARM bit numbers */
#define B(n) (1u << (n))
#define IACCVIOL B(0)
#define DACCVIOL B(1)
#define MUNSTKERR B(3)
#define MSTKERR B(4)
#define MLSPERR B(5)
#define MMARVALID B(7)
#define IBUSERR B(8)
#define PRECISERR B(9)
#define IMPRECISERR B(10)
#define UNSTKERR B(11)
#define STKERR B(12)
#define LSPERR B(13)
#define BFARVALID B(15)
#define UNDEFINSTR B(16)
#define INVSTATE B(17)
#define INVPC B(18)
#define NOCP B(19)
#define UNALIGNED B(24)
#define DIVBYZERO B(25)
#define VECTTBL B(1)
#define FORCED B(30)
#define DEBUGEVT B(31)

/* reserved: CFSR bits 2, 6, 14, 20-23, 26-31; HFSR bits 0, 2-29 */
#define CFSR_RESERVED (B(2) | B(6) | B(14) | 0x00F00000u | 0xFC000000u)
#define HFSR_RESERVED (B(0) | 0x3FFFFFFCu)

#define MMFAR_VAL 0x20001234u
#define BFAR_VAL 0x40021008u

static struct fault_report decode(uint32_t cfsr, uint32_t hfsr)
{
	struct fault_regs r = { .cfsr = cfsr, .hfsr = hfsr, .mmfar = MMFAR_VAL, .bfar = BFAR_VAL };
	struct fault_report rep;

	/* garbage in: the prompt says fault_decode sets every field */
	memset(&rep, 0xA5, sizeof(rep));
	fault_decode(&r, &rep);
	return rep;
}

static void expect(uint32_t cfsr, uint32_t hfsr, enum fault_cause cause, bool valid,
		   uint32_t addr)
{
	struct fault_report rep = decode(cfsr, hfsr);

	zassert_equal(rep.cause, cause, "CFSR=0x%08x HFSR=0x%08x: cause %d, want %d", cfsr,
		      hfsr, (int)rep.cause, (int)cause);
	zassert_equal(rep.addr_valid, valid, "CFSR=0x%08x HFSR=0x%08x: addr_valid %d, want %d",
		      cfsr, hfsr, (int)rep.addr_valid, (int)valid);
	zassert_equal(rep.addr, addr, "CFSR=0x%08x HFSR=0x%08x: addr 0x%08x, want 0x%08x", cfsr,
		      hfsr, rep.addr, addr);
}

static const struct {
	uint32_t bit;
	enum fault_cause cause;
} single[] = {
	{ IACCVIOL, FAULT_MM_INSTR_ACCESS },	{ DACCVIOL, FAULT_MM_DATA_ACCESS },
	{ MUNSTKERR, FAULT_MM_UNSTACKING },	{ MSTKERR, FAULT_MM_STACKING },
	{ MLSPERR, FAULT_MM_LAZY_FP },		{ IBUSERR, FAULT_BUS_INSTR },
	{ PRECISERR, FAULT_BUS_PRECISE },	{ IMPRECISERR, FAULT_BUS_IMPRECISE },
	{ UNSTKERR, FAULT_BUS_UNSTACKING },	{ STKERR, FAULT_BUS_STACKING },
	{ LSPERR, FAULT_BUS_LAZY_FP },		{ UNDEFINSTR, FAULT_USAGE_UNDEF_INSTR },
	{ INVSTATE, FAULT_USAGE_INVALID_STATE }, { INVPC, FAULT_USAGE_INVALID_PC },
	{ NOCP, FAULT_USAGE_NO_COPROC },	{ UNALIGNED, FAULT_USAGE_UNALIGNED },
	{ DIVBYZERO, FAULT_USAGE_DIV_BY_ZERO },
};

/* Rule 4: nothing set -> FAULT_NONE, no address. */
ZTEST(fault_decode, test_1_no_fault)
{
	expect(0, 0, FAULT_NONE, false, 0);
}

/* "address-valid bits, HFSR.DEBUGEVT and reserved bits are not fault causes" */
ZTEST(fault_decode, test_2_non_cause_bits_ignored)
{
	expect(CFSR_RESERVED, 0, FAULT_NONE, false, 0);
	expect(MMARVALID | BFARVALID, 0, FAULT_NONE, false, 0);
	expect(0, DEBUGEVT, FAULT_NONE, false, 0);
	expect(0, HFSR_RESERVED, FAULT_NONE, false, 0);
	expect(CFSR_RESERVED | MMARVALID | BFARVALID, DEBUGEVT | HFSR_RESERVED, FAULT_NONE,
	       false, 0);
}

/* Rule 2 with one bit set: each enum value maps to its ARMv7-M CFSR bit. */
ZTEST(fault_decode, test_3_each_cfsr_cause)
{
	for (size_t i = 0; i < ARRAY_SIZE(single); i++) {
		expect(single[i].bit, 0, single[i].cause, false, 0);
	}
}

/* Rule 2 before rule 3: an escalated fault (FORCED) reports the CFSR cause;
 * reserved CFSR bits around it change nothing.
 */
ZTEST(fault_decode, test_4_forced_reports_cfsr_cause)
{
	for (size_t i = 0; i < ARRAY_SIZE(single); i++) {
		expect(single[i].bit | FORCED, FORCED, single[i].cause, false, 0);
		expect(single[i].bit | CFSR_RESERVED, FORCED | DEBUGEVT, single[i].cause, false,
		       0);
	}
}

/* Rule 3: FORCED with no CFSR cause bit (only valid/reserved bits). */
ZTEST(fault_decode, test_5_forced_without_cfsr_cause)
{
	expect(0, FORCED, FAULT_HARD_FORCED, false, 0);
	expect(MMARVALID | BFARVALID | CFSR_RESERVED, FORCED | DEBUGEVT, FAULT_HARD_FORCED,
	       false, 0);
}

/* Rule 1: VECTTBL wins over everything, and it is not a MemManage/BusFault
 * cause, so no address is reported.
 */
ZTEST(fault_decode, test_6_vector_table_read_first)
{
	expect(0, VECTTBL, FAULT_HARD_VECTOR_READ, false, 0);
	expect(0, VECTTBL | FORCED, FAULT_HARD_VECTOR_READ, false, 0);
	expect(DACCVIOL | MMARVALID | PRECISERR | BFARVALID, VECTTBL | FORCED,
	       FAULT_HARD_VECTOR_READ, false, 0);
	expect(DIVBYZERO, VECTTBL, FAULT_HARD_VECTOR_READ, false, 0);
}

/* Rule 2: several cause bits -> the lowest CFSR bit number. */
ZTEST(fault_decode, test_7_lowest_bit_wins)
{
	expect(DACCVIOL | PRECISERR, FORCED, FAULT_MM_DATA_ACCESS, false, 0);
	expect(IBUSERR | UNDEFINSTR, 0, FAULT_BUS_INSTR, false, 0);
	expect(MSTKERR | MLSPERR, 0, FAULT_MM_STACKING, false, 0);
	expect(STKERR | LSPERR | NOCP, 0, FAULT_BUS_STACKING, false, 0);
	expect(UNALIGNED | DIVBYZERO, 0, FAULT_USAGE_UNALIGNED, false, 0);
	expect(NOCP | UNALIGNED, 0, FAULT_USAGE_NO_COPROC, false, 0);
	expect(MLSPERR | IBUSERR, 0, FAULT_MM_LAZY_FP, false, 0);
	expect(LSPERR | UNDEFINSTR, 0, FAULT_BUS_LAZY_FP, false, 0);
	/* a valid bit is not a cause even when it is the lowest bit set */
	expect(MMARVALID | IMPRECISERR, 0, FAULT_BUS_IMPRECISE, false, 0);
	expect(BFARVALID | INVSTATE, 0, FAULT_USAGE_INVALID_STATE, false, 0);
	expect(B(2) | B(6) | MUNSTKERR, 0, FAULT_MM_UNSTACKING, false, 0);
	expect(B(14) | B(20) | B(21) | B(22) | B(23) | DIVBYZERO, 0, FAULT_USAGE_DIV_BY_ZERO,
	       false, 0);
}

/* Fault address: MMFAR for a MemManage cause with MMARVALID, BFAR for a
 * BusFault cause with BFARVALID, otherwise invalid and 0.
 */
ZTEST(fault_decode, test_8_fault_address)
{
	expect(DACCVIOL | MMARVALID, 0, FAULT_MM_DATA_ACCESS, true, MMFAR_VAL);
	expect(DACCVIOL | MMARVALID, FORCED, FAULT_MM_DATA_ACCESS, true, MMFAR_VAL);
	expect(DACCVIOL, 0, FAULT_MM_DATA_ACCESS, false, 0);
	expect(PRECISERR | BFARVALID, FORCED, FAULT_BUS_PRECISE, true, BFAR_VAL);
	expect(PRECISERR, 0, FAULT_BUS_PRECISE, false, 0);
	/* the valid bit of the other class does not count */
	expect(DACCVIOL | BFARVALID, 0, FAULT_MM_DATA_ACCESS, false, 0);
	expect(PRECISERR | MMARVALID, 0, FAULT_BUS_PRECISE, false, 0);
	expect(DACCVIOL | PRECISERR | BFARVALID, 0, FAULT_MM_DATA_ACCESS, false, 0);
	expect(DACCVIOL | MMARVALID | PRECISERR | BFARVALID, 0, FAULT_MM_DATA_ACCESS, true,
	       MMFAR_VAL);
	/* UsageFault and forced HardFault never carry an address */
	expect(UNDEFINSTR | MMARVALID | BFARVALID, 0, FAULT_USAGE_UNDEF_INSTR, false, 0);
	expect(UNALIGNED | MMARVALID | BFARVALID, FORCED, FAULT_USAGE_UNALIGNED, false, 0);
	expect(MMARVALID | BFARVALID, FORCED, FAULT_HARD_FORCED, false, 0);
}

ZTEST_SUITE(fault_decode, NULL, NULL, NULL, NULL, NULL);
