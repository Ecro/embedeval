/* Hidden behaviour tests for modbus-003 (not shown to the model).
 *
 * Standard named by the prompt: Modbus over Serial Line V1.02
 *   2.5.1   RTU character = 11 bits; RTU frame <= 256 bytes
 *   2.5.1.1 frames separated by >= 3.5 character times of silence; a silence
 *           of more than 1.5 character times between two characters makes the
 *           frame incomplete -> discarded; above 19200 baud t1.5 = 750 us and
 *           t3.5 = 1750 us
 *   Figure "RTU transmission mode state diagram": initial state after power-up
 *           waits for t3.5 of silence (characters restart the wait); after t1.5
 *           the receiver is in "control and waiting": a character there flags
 *           the frame NOK; at t3.5 a NOK frame is deleted whole.
 * The receiver's own t1.5/t3.5 (from mb_rtu_timing) are used for the boundary
 * tests: the prompt says "use your rounded t1.5 and t3.5 for every comparison".
 */
#include <zephyr/ztest.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

extern int mb_rtu_timing(uint32_t baud, uint32_t *t15_us, uint32_t *t35_us);
extern void mb_rx_init(uint32_t baud, uint32_t now_us);
extern void mb_rx_byte(uint8_t byte, uint32_t t_us);
extern void mb_rx_tick(uint32_t now_us);

/* --- platform callback (provided by the grader) --- */
#define LOG_MAX 8
static int n_frames;
static size_t frame_lens[LOG_MAX];
static uint8_t frames[LOG_MAX][300];

void mb_rx_frame_ready(const uint8_t *frame, size_t len)
{
	if (n_frames < LOG_MAX) {
		frame_lens[n_frames] = len;
		memcpy(frames[n_frames], frame, MIN(len, sizeof(frames[0])));
	}
	n_frames++;
}

static uint32_t T15, T35;
static uint32_t CHAR_US; /* spacing of back-to-back characters in a frame */
static uint32_t now;

static void start(uint32_t baud, uint32_t t0)
{
	zassert_ok(mb_rtu_timing(baud, &T15, &T35), "mb_rtu_timing(%u) failed", baud);
	CHAR_US = (11U * 1000000U + baud - 1U) / baud;
	zassert_true(CHAR_US <= T15, "test setup: char time %u > t1.5 %u", CHAR_US, T15);
	n_frames = 0;
	mb_rx_init(baud, t0);
	/* leave the initial state: t3.5 of silence after power-up */
	now = t0 + T35;
	mb_rx_tick(now);
	zassert_equal(n_frames, 0, "a frame was reported right after mb_rx_init");
}

/* Sends n bytes back to back, the first one `gap` after `now`. */
static void send(const uint8_t *b, size_t n, uint32_t gap)
{
	for (size_t i = 0; i < n; i++) {
		now += (i == 0) ? gap : CHAR_US;
		mb_rx_byte(b[i], now);
	}
}

static void expect_frame(int idx, const uint8_t *b, size_t n, const char *what)
{
	zassert_true(n_frames > idx, "%s: frame %d not delivered (%d delivered)", what, idx,
		     n_frames);
	zassert_equal(frame_lens[idx], n, "%s: frame length %u, want %u", what,
		      (unsigned)frame_lens[idx], (unsigned)n);
	zassert_mem_equal(frames[idx], b, n, "%s: frame bytes differ", what);
}

static const uint8_t A[] = {0x11, 0x03, 0x00, 0x6B, 0x00, 0x03, 0x76, 0x87};
static const uint8_t B[] = {0x11, 0x06, 0x00, 0x01, 0x00, 0x03, 0x9A, 0x9B};
static uint8_t big[300];

/* "t1.5 and t3.5 ... rounded up"; 11-bit characters (2.5.1). The prompt's
 * rounding is applied to the exact value; one extra microsecond from rounding
 * the character time first is tolerated.
 */
static void expect_timing(uint32_t baud, uint32_t t15, uint32_t t35)
{
	uint32_t a = 0xDEAD, b = 0xBEEF;

	zassert_equal(mb_rtu_timing(baud, &a, &b), 0, "mb_rtu_timing(%u) != 0", baud);
	zassert_true(a == t15 || a == t15 + 1, "%u baud: t1.5 = %u us, want %u", baud, a, t15);
	zassert_true(b == t35 || b == t35 + 1, "%u baud: t3.5 = %u us, want %u", baud, b, t35);
}

ZTEST(modbus_003, test_01_timing_low_baud)
{
	expect_timing(4800, 3438, 8021);   /* 3437.5, 8020.83 */
	expect_timing(9600, 1719, 4011);   /* 1718.75, 4010.42 */
	expect_timing(14400, 1146, 2674);  /* 1145.83, 2673.61 */
	expect_timing(19200, 860, 2006);   /* 859.375, 2005.21: still computed */
}

/* 2.5.1.1: fixed values above 19200 baud */
ZTEST(modbus_003, test_02_timing_high_baud)
{
	expect_timing(19201, 750, 1750);
	expect_timing(38400, 750, 1750);
	expect_timing(115200, 750, 1750);
}

/* req 1: baud 0 -> -EINVAL, nothing stored */
ZTEST(modbus_003, test_03_timing_invalid)
{
	uint32_t a = 0x1234, b = 0x5678;

	zassert_equal(mb_rtu_timing(0, &a, &b), -EINVAL, "baud 0 accepted");
	zassert_equal(a, 0x1234, "t1.5 written for baud 0");
	zassert_equal(b, 0x5678, "t3.5 written for baud 0");
}

/* "A frame ends when t3.5 of silence has passed since its last character"
 * and is reported exactly once.
 */
ZTEST(modbus_003, test_04_frame_ends_after_t35)
{
	uint32_t last;

	start(9600, 1000);
	send(A, sizeof(A), 5000);
	last = now;
	mb_rx_tick(last + T15 + 1);
	mb_rx_tick(last + T35 - 1);
	zassert_equal(n_frames, 0, "frame reported before t3.5 of silence");
	mb_rx_tick(last + T35);
	zassert_equal(n_frames, 1, "frame not reported at t3.5 of silence (%d)", n_frames);
	expect_frame(0, A, sizeof(A), "single frame");
	mb_rx_tick(last + T35 + 10);
	mb_rx_tick(last + 100000);
	zassert_equal(n_frames, 1, "frame reported more than once");
}

/* "... or from the mb_rx_byte() call whose character arrives after that much
 * silence (report the finished frame before ... the new character, which
 * starts the next frame)"
 */
ZTEST(modbus_003, test_05_frame_ended_by_next_frame)
{
	start(9600, 0);
	send(A, sizeof(A), 5000);
	now += T35;
	mb_rx_byte(B[0], now);
	zassert_equal(n_frames, 1, "first frame not reported when the next one began");
	expect_frame(0, A, sizeof(A), "first frame");
	for (size_t i = 1; i < sizeof(B); i++) {
		now += CHAR_US;
		mb_rx_byte(B[i], now);
	}
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 2, "second frame not reported");
	expect_frame(1, B, sizeof(B), "second frame");
}

/* "a silent interval longer than t1.5 between two characters of a frame
 * breaks the frame" -- exactly t1.5 does not.
 */
ZTEST(modbus_003, test_06_gap_of_exactly_t15_is_allowed)
{
	start(9600, 0);
	send(A, 4, 5000);
	send(&A[4], 4, T15);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "frame with a t1.5 gap not delivered");
	expect_frame(0, A, sizeof(A), "t1.5 gap");
}

/* Gap of t1.5 + 1: the frame is broken and discarded whole -- including the
 * characters after the gap, which still belong to it (the frame only ends at
 * t3.5 of silence). The receiver recovers for the next frame.
 */
ZTEST(modbus_003, test_07_gap_over_t15_discards_whole_frame)
{
	start(9600, 0);
	send(A, 4, 5000);
	send(&A[4], 4, T15 + 1);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 0, "broken frame (or part of it) delivered: %d byte(s)",
		      n_frames ? (int)frame_lens[0] : 0);

	send(B, sizeof(B), T35 + 50);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "frame after a broken one not delivered (%d)", n_frames);
	expect_frame(0, B, sizeof(B), "frame after a broken one");
}

/* A gap just under t3.5 is still inside the frame (breaks it); a broken frame
 * followed directly (>= t3.5) by a good one: only the good one is delivered,
 * with none of the broken frame's bytes.
 */
ZTEST(modbus_003, test_08_broken_frame_then_next_frame_by_byte)
{
	start(9600, 0);
	send(A, 3, 5000);
	send(&A[3], 5, T35 - 1);
	send(B, sizeof(B), T35);
	zassert_equal(n_frames, 0, "broken frame delivered when the next began");
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "good frame not delivered (%d)", n_frames);
	expect_frame(0, B, sizeof(B), "good frame after a broken one");
}

/* State diagram: t1.5 expiring with no character only moves the receiver to
 * "control and waiting"; it is a character arriving there that breaks the
 * frame. A tick between t1.5 and t3.5 must not lose the frame.
 */
ZTEST(modbus_003, test_09_tick_between_t15_and_t35_keeps_frame)
{
	uint32_t last;

	start(9600, 0);
	send(A, sizeof(A), 5000);
	last = now;
	mb_rx_tick(last + T15);
	mb_rx_tick(last + T15 + 1);
	mb_rx_tick(last + (T15 + T35) / 2);
	zassert_equal(n_frames, 0, "frame reported before t3.5");
	mb_rx_tick(last + T35 + 3);
	zassert_equal(n_frames, 1, "frame lost after a tick past t1.5");
	expect_frame(0, A, sizeof(A), "tick in control-and-waiting");
}

/* State diagram, initial state: after power-up, characters are not taken
 * until t3.5 of silence has passed; each one restarts that wait.
 */
ZTEST(modbus_003, test_10_initial_state_waits_for_t35)
{
	uint32_t t;

	n_frames = 0;
	zassert_ok(mb_rtu_timing(9600, &T15, &T35), "timing");
	CHAR_US = 1146;
	mb_rx_init(9600, 10000);
	/* line noise right after power-up: a burst, then t3.5 of silence */
	t = 10000 + 200;
	for (int i = 0; i < 6; i++) {
		mb_rx_byte((uint8_t)(0xF0 + i), t);
		t += CHAR_US;
	}
	t -= CHAR_US;
	mb_rx_tick(t + T35);
	zassert_equal(n_frames, 0, "noise received in the initial state was delivered");

	/* now idle: a real frame is received */
	now = t + T35;
	send(A, sizeof(A), 300);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "first frame after the initial state not delivered");
	expect_frame(0, A, sizeof(A), "first frame");
}

/* Initial state: a character before t3.5 of silence restarts the wait, so a
 * frame that begins less than t3.5 after it is not taken; one that begins
 * t3.5 after the last character is.
 */
ZTEST(modbus_003, test_11_initial_state_restarts_on_character)
{
	n_frames = 0;
	zassert_ok(mb_rtu_timing(9600, &T15, &T35), "timing");
	CHAR_US = 1146;
	mb_rx_init(9600, 0);
	mb_rx_byte(0x55, T35 - 1);        /* noise before t3.5: restart the wait */
	now = T35 - 1;
	send(B, sizeof(B), T35 - 1);      /* begins < t3.5 after the noise */
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 0, "frame received during the initial state was delivered");

	n_frames = 0;
	mb_rx_init(9600, 0);
	now = 0;
	send(A, sizeof(A), T35);          /* begins exactly t3.5 after power-up */
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "frame starting t3.5 after power-up not delivered");
	expect_frame(0, A, sizeof(A), "frame t3.5 after power-up");
}

/* mb_rx_init: "Any partly received frame is forgotten" */
ZTEST(modbus_003, test_12_init_forgets_partial_frame)
{
	start(9600, 0);
	send(A, 5, 5000);
	mb_rx_init(9600, now + 10);
	mb_rx_tick(now + 10 + T35);
	zassert_equal(n_frames, 0, "partial frame delivered after mb_rx_init");
	now += 10 + T35;
	send(B, sizeof(B), 100);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "frame after re-init not delivered");
	expect_frame(0, B, sizeof(B), "frame after re-init");
}

/* "Discard a frame longer than the maximum RTU frame size" (256, 2.5.1) */
ZTEST(modbus_003, test_13_max_frame_size)
{
	for (int i = 0; i < 300; i++) {
		big[i] = (uint8_t)(i * 7 + 3);
	}
	start(19200, 0);
	send(big, 256, 5000);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "256-byte frame not delivered");
	expect_frame(0, big, 256, "256-byte frame");

	send(big, 257, T35);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "257-byte frame (or part of it) delivered");

	send(A, sizeof(A), T35);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 2, "frame after an over-long one not delivered");
	expect_frame(1, A, sizeof(A), "frame after an over-long one");
}

/* "every intact frame of 1 to the maximum number of bytes" */
ZTEST(modbus_003, test_14_one_byte_frame)
{
	static const uint8_t one[] = {0x42};

	start(9600, 0);
	send(one, 1, 7000);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "1-byte frame not delivered");
	expect_frame(0, one, 1, "1-byte frame");
}

/* "free-running 32-bit microsecond counter that wraps around" */
ZTEST(modbus_003, test_15_counter_wraparound)
{
	start(9600, 0xFFFFE000U);
	/* frame whose characters straddle 0xFFFFFFFF -> 0 */
	now = 0xFFFFFFFFU - 3 * 1146U;
	send(A, sizeof(A), 0);
	zassert_true(now < 0x10000U, "test setup: frame did not wrap");
	mb_rx_tick(now + T35 - 1);
	zassert_equal(n_frames, 0, "frame reported before t3.5 across the wrap");
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "frame across the counter wrap not delivered");
	expect_frame(0, A, sizeof(A), "frame across the wrap");

	/* t1.5 violation measured across the wrap */
	start(9600, 0xFFFFE000U);
	now = 0xFFFFFFFFU - 2 * 1146U;
	send(B, 3, 0);
	send(&B[3], 5, T15 + 1);
	zassert_true(now < 0x10000U, "test setup: frame did not wrap");
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 0, "broken frame across the wrap delivered");
}

/* High baud rate: fixed t1.5 = 750 us and t3.5 = 1750 us drive the receiver */
ZTEST(modbus_003, test_16_high_baud_receiver)
{
	start(115200, 0);
	zassert_true(T15 <= 751 && T35 <= 1751, "test setup");
	send(A, 4, 3000);
	send(&A[4], 4, T15);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "115200 baud frame with a t1.5 gap not delivered");
	expect_frame(0, A, sizeof(A), "115200 baud");

	send(B, 4, T35);
	send(&B[4], 4, T15 + 1);
	mb_rx_tick(now + T35);
	zassert_equal(n_frames, 1, "115200 baud frame with a gap over t1.5 delivered");
}

ZTEST_SUITE(modbus_003, NULL, NULL, NULL, NULL, NULL);
