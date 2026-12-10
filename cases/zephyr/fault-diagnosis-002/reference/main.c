/*
 * Exception stack frame unwinding for ARMv7-M with the FP extension
 * (ARMv7-M ARM B1.5.6 exception entry, B1.5.7 stack alignment,
 * B1.5.8 EXC_RETURN).
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/sys/util.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>

int target_read_u32(uint32_t addr, uint32_t *val);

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

/* EXC_RETURN bits */
#define EXC_RETURN_SPSEL      BIT(2) /* 1: frame on PSP */
#define EXC_RETURN_MODE       BIT(3) /* 1: return to Thread mode */
#define EXC_RETURN_FTYPE      BIT(4) /* 0: extended (FP) frame */

/* Basic frame word offsets */
#define FRAME_R0     0
#define FRAME_R1     1
#define FRAME_R2     2
#define FRAME_R3     3
#define FRAME_R12    4
#define FRAME_LR     5
#define FRAME_PC     6
#define FRAME_XPSR   7
/* Extended frame: S0-S15 at words 8-23, FPSCR at 24, reserved at 25 */
#define FRAME_FPSCR  24

#define BASIC_FRAME_SIZE    0x20u
#define EXTENDED_FRAME_SIZE 0x68u

/* xPSR bit 9: a padding word was inserted to 8-byte align the frame */
#define XPSR_STKALIGN       BIT(9)

static bool exc_return_valid(uint32_t exc_return)
{
	switch (exc_return) {
	case 0xFFFFFFF1u: /* Handler, MSP, basic */
	case 0xFFFFFFF9u: /* Thread, MSP, basic */
	case 0xFFFFFFFDu: /* Thread, PSP, basic */
	case 0xFFFFFFE1u: /* Handler, MSP, extended */
	case 0xFFFFFFE9u: /* Thread, MSP, extended */
	case 0xFFFFFFEDu: /* Thread, PSP, extended */
		return true;
	default:
		return false;
	}
}

static int read_word(uint32_t base, unsigned int index, uint32_t *val)
{
	return target_read_u32(base + 4u * index, val);
}

int exc_frame_unwind(uint32_t exc_return, uint32_t msp, uint32_t psp,
		     struct exc_frame *out)
{
	static const struct {
		unsigned int index;
		size_t offset;
	} regs[] = {
		{ FRAME_R0, offsetof(struct exc_frame, r0) },
		{ FRAME_R1, offsetof(struct exc_frame, r1) },
		{ FRAME_R2, offsetof(struct exc_frame, r2) },
		{ FRAME_R3, offsetof(struct exc_frame, r3) },
		{ FRAME_R12, offsetof(struct exc_frame, r12) },
		{ FRAME_LR, offsetof(struct exc_frame, lr) },
		{ FRAME_PC, offsetof(struct exc_frame, pc) },
		{ FRAME_XPSR, offsetof(struct exc_frame, xpsr) },
	};
	uint32_t frame;
	uint32_t size;
	int err;

	if (!exc_return_valid(exc_return)) {
		return -EINVAL;
	}

	out->on_psp = (exc_return & EXC_RETURN_SPSEL) != 0U;
	out->from_thread = (exc_return & EXC_RETURN_MODE) != 0U;
	out->fp_frame = (exc_return & EXC_RETURN_FTYPE) == 0U;

	frame = out->on_psp ? psp : msp;
	out->frame_addr = frame;

	for (size_t i = 0; i < ARRAY_SIZE(regs); i++) {
		uint32_t *dst = (uint32_t *)((uint8_t *)out + regs[i].offset);

		err = read_word(frame, regs[i].index, dst);
		if (err != 0) {
			return err;
		}
	}

	out->fpscr = 0;
	size = BASIC_FRAME_SIZE;
	if (out->fp_frame) {
		err = read_word(frame, FRAME_FPSCR, &out->fpscr);
		if (err != 0) {
			return err;
		}
		size = EXTENDED_FRAME_SIZE;
	}

	out->sp_before = frame + size;
	if (out->xpsr & XPSR_STKALIGN) {
		out->sp_before += 4u;
	}
	return 0;
}

int main(void)
{
	printk("exception frame unwinder ready\n");
	return 0;
}
