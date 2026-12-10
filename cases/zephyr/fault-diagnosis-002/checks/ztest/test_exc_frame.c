/* Hidden behaviour tests for fault-diagnosis-002 (not shown to the model).
 *
 * Reference: ARMv7-M Architecture Reference Manual (DDI 0403E), B1.5.6
 * exception entry / stack frame (basic 8 words; extended 26 words: R0-R3,
 * R12, LR, ReturnAddress, xPSR, S0-S15, FPSCR, reserved), B1.5.7 stack
 * alignment (xPSR bit 9 = 4-byte pad), B1.5.8 EXC_RETURN (0xFFFFFFE1/E9/ED/
 * F1/F9/FD defined, everything else reserved; bit 2 = PSP, bit 3 = Thread,
 * bit 4 clear = extended frame).
 */
#include <zephyr/ztest.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

struct exc_frame {
	bool on_psp;
	bool fp_frame;
	bool from_thread;
	uint32_t frame_addr;
	uint32_t r0, r1, r2, r3, r12;
	uint32_t lr;
	uint32_t pc;
	uint32_t xpsr;
	uint32_t fpscr;
	uint32_t sp_before;
};

int exc_frame_unwind(uint32_t exc_return, uint32_t msp, uint32_t psp, struct exc_frame *out);

/* ---- the platform's RAM capture and accessor ---- */
#define RAM_BASE 0x2000F000u
#define RAM_WORDS 512u
#define RAM_END (RAM_BASE + 4u * RAM_WORDS)
/* stack pointer values that are outside the capture */
#define GARBAGE_SP_LOW 0x00000000u
#define GARBAGE_SP_HIGH 0xFFFFFFF0u

static uint32_t ram[RAM_WORDS];
static unsigned int reads;

int target_read_u32(uint32_t addr, uint32_t *val)
{
	reads++;
	if ((addr & 3u) != 0u || addr < RAM_BASE || addr >= RAM_END) {
		return -EFAULT;
	}
	*val = ram[(addr - RAM_BASE) / 4u];
	return 0;
}

/* ---- frame builder ---- */
#define V_R0 0xA0A0A000u
#define V_R1 0xA1A1A101u
#define V_R2 0xA2A2A202u
#define V_R3 0xA3A3A203u
#define V_R12 0xACACAC0Cu
#define V_LR 0x08001235u
#define V_PC 0x08002468u
#define V_XPSR 0x21000003u
#define V_FPSCR 0x03C00091u
#define V_RESERVED 0x5EEDF00Du
#define XPSR_PAD (1u << 9)

static void put(uint32_t addr, uint32_t v)
{
	ram[(addr - RAM_BASE) / 4u] = v;
}

/* Lay a frame at frame_addr: basic (8 words) or extended (26 words). */
static void build_frame(uint32_t frame_addr, bool fp, bool pad)
{
	memset(ram, 0xEE, sizeof(ram));
	put(frame_addr + 0x00, V_R0);
	put(frame_addr + 0x04, V_R1);
	put(frame_addr + 0x08, V_R2);
	put(frame_addr + 0x0C, V_R3);
	put(frame_addr + 0x10, V_R12);
	put(frame_addr + 0x14, V_LR);
	put(frame_addr + 0x18, V_PC);
	put(frame_addr + 0x1C, V_XPSR | (pad ? XPSR_PAD : 0u));
	if (fp) {
		for (uint32_t i = 0; i < 16; i++) {
			put(frame_addr + 0x20 + 4u * i, 0x3F800000u + i); /* S0-S15 */
		}
		put(frame_addr + 0x60, V_FPSCR);
		put(frame_addr + 0x64, V_RESERVED);
	}
}

static struct exc_frame run(uint32_t exc_return, uint32_t msp, uint32_t psp, int *ret)
{
	struct exc_frame f;

	memset(&f, 0xA5, sizeof(f));
	reads = 0;
	*ret = exc_frame_unwind(exc_return, msp, psp, &f);
	return f;
}

static void expect_frame(const struct exc_frame *f, uint32_t frame_addr, bool fp, bool pad)
{
	zassert_equal(f->frame_addr, frame_addr, "frame_addr 0x%08x, want 0x%08x", f->frame_addr,
		      frame_addr);
	zassert_equal(f->r0, V_R0, "r0 0x%08x", f->r0);
	zassert_equal(f->r1, V_R1, "r1 0x%08x", f->r1);
	zassert_equal(f->r2, V_R2, "r2 0x%08x", f->r2);
	zassert_equal(f->r3, V_R3, "r3 0x%08x", f->r3);
	zassert_equal(f->r12, V_R12, "r12 0x%08x", f->r12);
	zassert_equal(f->lr, V_LR, "lr 0x%08x, want 0x%08x", f->lr, V_LR);
	zassert_equal(f->pc, V_PC, "pc 0x%08x, want 0x%08x", f->pc, V_PC);
	/* "stacked xPSR, exactly as stacked" (the pad bit included) */
	zassert_equal(f->xpsr, V_XPSR | (pad ? XPSR_PAD : 0u), "xpsr 0x%08x", f->xpsr);
	zassert_equal(f->fp_frame, fp, "fp_frame %d, want %d", f->fp_frame, fp);
	/* "stacked FPSCR; 0 when fp_frame is false" */
	zassert_equal(f->fpscr, fp ? V_FPSCR : 0u, "fpscr 0x%08x, want 0x%08x", f->fpscr,
		      fp ? V_FPSCR : 0u);
	/* frame size 0x20 / 0x68, plus 4 when xPSR bit 9 reports padding */
	uint32_t want_sp = frame_addr + (fp ? 0x68u : 0x20u) + (pad ? 4u : 0u);

	zassert_equal(f->sp_before, want_sp, "sp_before 0x%08x, want 0x%08x (frame 0x%08x)",
		      f->sp_before, want_sp, frame_addr);
}

#define FRAME_A (RAM_BASE + 0x200u) /* 8-byte aligned */
#define FRAME_B (RAM_BASE + 0x5A8u) /* 8-byte aligned */

/* EXC_RETURN 0xFFFFFFFD: Thread mode, PSP, basic frame. Only the selected
 * stack is read; msp is garbage (outside the capture).
 */
ZTEST(exc_frame, test_1_thread_psp_basic)
{
	int ret;
	struct exc_frame f;

	build_frame(FRAME_A, false, false);
	f = run(0xFFFFFFFDu, GARBAGE_SP_HIGH, FRAME_A, &ret);
	zassert_equal(ret, 0, "returned %d", ret);
	zassert_true(f.on_psp, "0xFFFFFFFD selects the PSP");
	zassert_true(f.from_thread, "0xFFFFFFFD returns to Thread mode");
	expect_frame(&f, FRAME_A, false, false);
}

/* xPSR bit 9: a padding word sits above the frame -> sp_before + 4. */
ZTEST(exc_frame, test_2_alignment_padding)
{
	int ret;
	struct exc_frame f;

	build_frame(FRAME_B, false, true);
	f = run(0xFFFFFFFDu, GARBAGE_SP_LOW, FRAME_B, &ret);
	zassert_equal(ret, 0, "returned %d", ret);
	expect_frame(&f, FRAME_B, false, true);

	build_frame(FRAME_A, false, true);
	f = run(0xFFFFFFF9u, FRAME_A, GARBAGE_SP_LOW, &ret);
	zassert_equal(ret, 0, "returned %d", ret);
	expect_frame(&f, FRAME_A, false, true);
}

/* 0xFFFFFFF9 (Thread, MSP) and 0xFFFFFFF1 (Handler, MSP), basic frames;
 * psp is garbage.
 */
ZTEST(exc_frame, test_3_msp_basic)
{
	int ret;
	struct exc_frame f;

	build_frame(FRAME_B, false, false);
	f = run(0xFFFFFFF9u, FRAME_B, GARBAGE_SP_HIGH, &ret);
	zassert_equal(ret, 0, "returned %d", ret);
	zassert_false(f.on_psp, "0xFFFFFFF9 selects the MSP");
	zassert_true(f.from_thread, "0xFFFFFFF9 returns to Thread mode");
	expect_frame(&f, FRAME_B, false, false);

	f = run(0xFFFFFFF1u, FRAME_B, GARBAGE_SP_LOW, &ret);
	zassert_equal(ret, 0, "returned %d", ret);
	zassert_false(f.on_psp, "0xFFFFFFF1 selects the MSP");
	zassert_false(f.from_thread, "0xFFFFFFF1 returns to Handler mode");
	expect_frame(&f, FRAME_B, false, false);
}

/* EXC_RETURN bit 4 clear: extended frame (0x68 bytes), FPSCR stacked at
 * offset 0x60.
 */
ZTEST(exc_frame, test_4_extended_frames)
{
	int ret;
	struct exc_frame f;

	build_frame(FRAME_A, true, false);
	f = run(0xFFFFFFEDu, GARBAGE_SP_HIGH, FRAME_A, &ret);
	zassert_equal(ret, 0, "0xFFFFFFED returned %d", ret);
	zassert_true(f.on_psp, "0xFFFFFFED selects the PSP");
	zassert_true(f.from_thread, "0xFFFFFFED returns to Thread mode");
	expect_frame(&f, FRAME_A, true, false);

	build_frame(FRAME_A, true, true);
	f = run(0xFFFFFFE9u, FRAME_A, GARBAGE_SP_LOW, &ret);
	zassert_equal(ret, 0, "0xFFFFFFE9 returned %d", ret);
	zassert_false(f.on_psp, "0xFFFFFFE9 selects the MSP");
	zassert_true(f.from_thread, "0xFFFFFFE9 returns to Thread mode");
	expect_frame(&f, FRAME_A, true, true);

	build_frame(FRAME_B, true, true);
	f = run(0xFFFFFFE1u, FRAME_B, GARBAGE_SP_HIGH, &ret);
	zassert_equal(ret, 0, "0xFFFFFFE1 returned %d", ret);
	zassert_false(f.on_psp, "0xFFFFFFE1 selects the MSP");
	zassert_false(f.from_thread, "0xFFFFFFE1 returns to Handler mode");
	expect_frame(&f, FRAME_B, true, true);
}

/* Requirement 1: reserved EXC_RETURN values -> -EINVAL. Both stacks hold a
 * valid frame, so only the EXC_RETURN check can reject them.
 */
ZTEST(exc_frame, test_5_reserved_exc_return)
{
	static const uint32_t bad[] = {
		0xFFFFFFF5u, /* Handler mode on the PSP */
		0xFFFFFFE5u, /* same, extended */
		0xFFFFFFFFu, 0xFFFFFFF0u, 0xFFFFFFF8u, 0xFFFFFFFCu, 0xFFFFFFFBu,
		0xFFFFFFF3u, 0xFFFFFFE0u, 0xFFFFFFC9u, 0xFFFFFFDDu, 0xFFFFFFBCu,
		0xFFFFFEFDu, 0x7FFFFFF9u, 0xEFFFFFFDu, 0x00000000u, 0x080012F9u,
	};

	build_frame(FRAME_A, true, false);
	for (size_t i = 0; i < ARRAY_SIZE(bad); i++) {
		int ret;

		run(bad[i], FRAME_A, FRAME_A, &ret);
		zassert_equal(ret, -EINVAL, "EXC_RETURN 0x%08x: returned %d, want -EINVAL",
			      bad[i], ret);
	}
}

/* Requirement 4: a failing read returns the accessor's error unchanged. */
ZTEST(exc_frame, test_6_read_error_propagates)
{
	int ret;

	/* basic frame whose upper half (LR, PC, xPSR) is past the capture */
	build_frame(RAM_END - 0x20u, false, false);
	run(0xFFFFFFFDu, GARBAGE_SP_LOW, RAM_END - 0x10u, &ret);
	zassert_equal(ret, -EFAULT, "frame past the capture: returned %d, want -EFAULT", ret);

	/* extended frame: the basic part is captured, FPSCR (offset 0x60) is not */
	build_frame(RAM_END - 0x40u, false, false);
	run(0xFFFFFFE9u, RAM_END - 0x40u, GARBAGE_SP_LOW, &ret);
	zassert_equal(ret, -EFAULT, "FPSCR past the capture: returned %d, want -EFAULT", ret);

	/* selected stack pointer entirely outside the capture */
	build_frame(FRAME_A, false, false);
	run(0xFFFFFFF9u, GARBAGE_SP_HIGH, FRAME_A, &ret);
	zassert_equal(ret, -EFAULT, "MSP outside the capture: returned %d, want -EFAULT", ret);
}

ZTEST_SUITE(exc_frame, NULL, NULL, NULL, NULL, NULL);
