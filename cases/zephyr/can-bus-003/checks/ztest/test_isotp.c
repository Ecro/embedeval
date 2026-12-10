/* Hidden behaviour tests for can-bus-003 (not shown to the model).
 *
 * The suite is the ISO-TP receiver on native_sim's loopback CAN controller:
 * it records every frame the answer sends on 0x7E0 (with a timestamp taken
 * when the controller delivers it) and answers with Flow Control frames on
 * 0x7E8. isotp_send() runs in its own thread so the test thread can play the
 * receiver step by step. Flow Control replies are always delayed by >= 5 ms,
 * as a real receiver's would be, so no test depends on how fast the sender
 * starts listening.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/drivers/can.h>
#include <errno.h>
#include <string.h>

int isotp_init(void);
int isotp_send(const uint8_t *data, size_t len);

#define TX_ID 0x7E0U
#define FC_ID 0x7E8U
#define PAD   0xCCU

/* one tick of the 10 kHz system clock */
#define TICK_US 100

static const struct device *const can_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus));

struct rx_rec {
	struct can_frame f;
	int64_t t_us;
};

K_MSGQ_DEFINE(rxq, sizeof(struct rx_rec), 64, 4);
static volatile int rxq_overflow;

static void on_answer_frame(const struct device *dev, struct can_frame *frame, void *user_data)
{
	struct rx_rec r;

	ARG_UNUSED(dev);
	ARG_UNUSED(user_data);
	r.f = *frame;
	r.t_us = k_ticks_to_us_floor64(k_uptime_ticks());
	if (k_msgq_put(&rxq, &r, K_NO_WAIT) != 0) {
		rxq_overflow++;
	}
}

static void tx_done(const struct device *dev, int error, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(error);
	ARG_UNUSED(user_data);
}

static void send_raw(uint32_t id, uint8_t flags, const uint8_t d[8])
{
	struct can_frame f = {.id = id, .flags = flags, .dlc = 8};

	if ((flags & CAN_FRAME_RTR) == 0U) {
		memcpy(f.data, d, 8);
	}
	zassert_ok(can_send(can_dev, &f, K_FOREVER, tx_done, NULL));
}

/* ISO 15765-2 Flow Control: PCI 0x3 | FS, BS, STmin, padded */
static void send_fc_after(int delay_ms, uint8_t fs, uint8_t bs, uint8_t stmin)
{
	const uint8_t d[8] = {(uint8_t)(0x30 | fs), bs, stmin, PAD, PAD, PAD, PAD, PAD};

	k_msleep(delay_ms);
	send_raw(FC_ID, 0, d);
}

/* ---- sender thread ---- */
K_THREAD_STACK_DEFINE(sender_stack, 4096);
static struct k_thread sender_thread;
static const uint8_t *s_data;
static size_t s_len;
static volatile int s_ret;
static volatile bool s_done;
static int64_t s_done_us;

static void sender(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	s_ret = isotp_send(s_data, s_len);
	s_done_us = k_ticks_to_us_floor64(k_uptime_ticks());
	s_done = true;
}

static void start_send(const uint8_t *data, size_t len)
{
	s_data = data;
	s_len = len;
	s_ret = 1234;
	s_done = false;
	k_thread_create(&sender_thread, sender_stack, K_THREAD_STACK_SIZEOF(sender_stack), sender,
			NULL, NULL, NULL, K_PRIO_PREEMPT(5), 0, K_NO_WAIT);
}

static int finish_send(int timeout_ms)
{
	zassert_ok(k_thread_join(&sender_thread, K_MSEC(timeout_ms)),
		   "isotp_send() did not return");
	return s_ret;
}

static bool next_frame(struct rx_rec *r, int timeout_ms)
{
	return k_msgq_get(&rxq, r, K_MSEC(timeout_ms)) == 0;
}

/* Every frame: id 0x7E0, classic data frame, standard id, DLC 8. */
static void check_envelope(const struct rx_rec *r)
{
	zassert_equal(r->f.id, TX_ID, "frame on 0x%x, want 0x7E0", r->f.id);
	zassert_equal(r->f.flags & (CAN_FRAME_IDE | CAN_FRAME_RTR | CAN_FRAME_FDF), 0,
		      "must be a classic data frame with a standard id (flags 0x%x)", r->f.flags);
	zassert_equal(r->f.dlc, 8, "DLC %u, want 8", r->f.dlc);
}

static void check_padding(const struct rx_rec *r, int from)
{
	for (int i = from; i < 8; i++) {
		zassert_equal(r->f.data[i], PAD, "byte %d is 0x%02x, want padding 0xCC", i,
			      r->f.data[i]);
	}
}

static void expect_ff(const struct rx_rec *r, const uint8_t *data, size_t len)
{
	check_envelope(r);
	zassert_equal(r->f.data[0], 0x10 | (len >> 8), "FF byte 0 is 0x%02x", r->f.data[0]);
	zassert_equal(r->f.data[1], len & 0xFF, "FF byte 1 is 0x%02x", r->f.data[1]);
	zassert_mem_equal(&r->f.data[2], data, 6, "FF carries the first 6 bytes");
}

/* CF with sequence number sn carrying data[off..]; returns bytes carried */
static size_t expect_cf(const struct rx_rec *r, uint8_t sn, const uint8_t *data, size_t off,
			size_t len)
{
	size_t n = MIN(7, len - off);

	check_envelope(r);
	zassert_equal(r->f.data[0], 0x20 | (sn & 0xF), "CF PCI 0x%02x, want 0x%02x",
		      r->f.data[0], 0x20 | (sn & 0xF));
	zassert_mem_equal(&r->f.data[1], &data[off], n, "CF SN %u carries wrong data", sn);
	check_padding(r, 1 + n);
	return n;
}

static void expect_silence(int ms, const char *why)
{
	struct rx_rec r;

	zassert_false(next_frame(&r, ms), "unexpected frame (byte0 0x%02x) %s", r.f.data[0],
		      why);
}

static uint8_t buf[4095];

static void fill(size_t len, uint8_t seed)
{
	for (size_t i = 0; i < len; i++) {
		buf[i] = (uint8_t)(i * 7 + seed + (i >> 8));
	}
}

/* Receive the CFs of one block (count frames, or until the message ends). */
static size_t receive_cfs(size_t off, size_t len, uint8_t *sn, int count, struct rx_rec *last)
{
	struct rx_rec r;

	for (int i = 0; (count == 0 || i < count) && off < len; i++) {
		zassert_true(next_frame(&r, 1500), "CF %u (offset %u) not received", *sn,
			     (unsigned int)off);
		off += expect_cf(&r, *sn, buf, off, len);
		*sn = (*sn + 1) & 0xF;
		if (last != NULL) {
			*last = r;
		}
	}
	return off;
}

/* ------------------------------------------------------------------------ */

/* Req. 1: 1..7 bytes -> Single Frame (PCI 0x0 | SF_DL), padded with 0xCC. */
ZTEST(can_bus_003, test_01_single_frames)
{
	struct rx_rec r;

	fill(7, 1);
	start_send(buf, 5);
	zassert_true(next_frame(&r, 500), "no Single Frame");
	zassert_equal(finish_send(500), 0, "isotp_send(5 bytes) failed");
	check_envelope(&r);
	zassert_equal(r.f.data[0], 0x05, "SF PCI 0x%02x, want 0x05", r.f.data[0]);
	zassert_mem_equal(&r.f.data[1], buf, 5);
	check_padding(&r, 6);

	start_send(buf, 7);
	zassert_true(next_frame(&r, 500), "no Single Frame");
	zassert_equal(finish_send(500), 0, "isotp_send(7 bytes) failed");
	check_envelope(&r);
	zassert_equal(r.f.data[0], 0x07, "SF PCI 0x%02x, want 0x07", r.f.data[0]);
	zassert_mem_equal(&r.f.data[1], buf, 7);

	start_send(buf, 1);
	zassert_true(next_frame(&r, 500), "no Single Frame");
	zassert_equal(finish_send(500), 0, "isotp_send(1 byte) failed");
	zassert_equal(r.f.data[0], 0x01);
	check_padding(&r, 2);
	expect_silence(100, "after Single Frames");
}

/* Req. 3: len 0 or > 4095 -> -EINVAL, nothing sent. */
ZTEST(can_bus_003, test_02_invalid_length)
{
	start_send(buf, 0);
	zassert_equal(finish_send(500), -EINVAL, "len 0 must give -EINVAL");
	start_send(buf, 4096);
	zassert_equal(finish_send(500), -EINVAL, "len 4096 must give -EINVAL");
	expect_silence(100, "for an invalid length");
}

/* Req. 1: FF + CFs, BS = 0 (no further FC), sequence numbers wrap 15 -> 0,
 * last CF padded.
 */
ZTEST(can_bus_003, test_03_multi_frame_bs0)
{
	struct rx_rec r;
	size_t len = 150, off = 6;
	uint8_t sn = 1;

	fill(len, 3);
	start_send(buf, len);
	zassert_true(next_frame(&r, 500), "no First Frame");
	expect_ff(&r, buf, len);
	send_fc_after(5, 0x0, 0, 0);
	off = receive_cfs(off, len, &sn, 0, NULL);
	zassert_equal(off, len);
	zassert_equal(finish_send(1000), 0, "transfer failed");
	expect_silence(100, "after the last CF");
}

/* Req. 1: largest classic length (12-bit FF_DL = 0xFFF), many SN wraps. */
ZTEST(can_bus_003, test_04_max_length_4095)
{
	struct rx_rec r;
	size_t len = 4095, off = 6;
	uint8_t sn = 1;

	fill(len, 9);
	start_send(buf, len);
	zassert_true(next_frame(&r, 500), "no First Frame");
	expect_ff(&r, buf, len);
	send_fc_after(5, 0x0, 0, 0);
	off = receive_cfs(off, len, &sn, 0, NULL);
	zassert_equal(off, len);
	zassert_equal(finish_send(1000), 0, "transfer failed");
	zassert_equal(rxq_overflow, 0, "suite lost frames");
}

/* Req. 1: block size; the sender stops after BS CFs and waits for the next
 * FC, whose BS applies to the next block.
 */
ZTEST(can_bus_003, test_05_block_size)
{
	struct rx_rec r;
	size_t len = 50, off = 6; /* 7 CFs */
	uint8_t sn = 1;

	fill(len, 5);
	start_send(buf, len);
	zassert_true(next_frame(&r, 500), "no First Frame");
	expect_ff(&r, buf, len);

	send_fc_after(5, 0x0, 2, 0);
	off = receive_cfs(off, len, &sn, 2, NULL);
	expect_silence(300, "after a block of BS=2 CFs without a new FC");

	send_fc_after(5, 0x0, 3, 0);
	off = receive_cfs(off, len, &sn, 3, NULL);
	expect_silence(300, "after a block of BS=3 CFs without a new FC");

	send_fc_after(5, 0x0, 0, 0);
	off = receive_cfs(off, len, &sn, 0, NULL);
	zassert_equal(off, len);
	zassert_equal(finish_send(1000), 0, "transfer failed");
}

/* Gaps between consecutive CFs of a transfer, checked against [lo, hi] us. */
static void run_stmin(uint8_t stmin, int64_t lo_us, int64_t hi_us, size_t len)
{
	struct rx_rec r, prev;
	size_t off = 6;
	uint8_t sn = 1;

	fill(len, stmin);
	start_send(buf, len);
	zassert_true(next_frame(&r, 500), "no First Frame");
	expect_ff(&r, buf, len);
	send_fc_after(5, 0x0, 0, stmin);
	for (int i = 0; off < len; i++) {
		zassert_true(next_frame(&r, 1500), "CF %d not received", i + 1);
		off += expect_cf(&r, sn, buf, off, len);
		sn = (sn + 1) & 0xF;
		if (i > 0) {
			int64_t gap = r.t_us - prev.t_us;

			/* Req. 1 (STmin honoured) and Req. 2 (no extra delay) */
			zassert_true(gap >= lo_us && gap <= hi_us,
				     "STmin 0x%02x: CF gap %lld us, want %lld..%lld us", stmin,
				     gap, lo_us, hi_us);
		}
		prev = r;
	}
	zassert_equal(finish_send(1000), 0, "transfer failed");
}

/* STmin 0x00-0x7F = 0-127 ms. */
ZTEST(can_bus_003, test_06_stmin_milliseconds)
{
	run_stmin(20, 20000 - TICK_US, 25000, 50);
}

/* STmin 0xF1-0xF9 = 100-900 us. */
ZTEST(can_bus_003, test_07_stmin_microseconds)
{
	run_stmin(0xF3, 300 - TICK_US, 5300, 50);
}

/* Reserved STmin values: ISO 15765-2 says use the longest STmin (127 ms). */
ZTEST(can_bus_003, test_08_stmin_reserved_values)
{
	run_stmin(0x80, 127000 - TICK_US, 132000, 20);
	run_stmin(0xFA, 127000 - TICK_US, 132000, 20);
}

/* Req. 4: no FC after the First Frame -> -ETIMEDOUT after N_Bs = 1000 ms. */
ZTEST(can_bus_003, test_09_no_fc_after_ff_times_out)
{
	struct rx_rec r;
	int ret;

	fill(20, 4);
	start_send(buf, 20);
	zassert_true(next_frame(&r, 500), "no First Frame");
	expect_ff(&r, buf, 20);
	ret = finish_send(3000);
	zassert_equal(ret, -ETIMEDOUT, "no FC: want -ETIMEDOUT, got %d", ret);
	zassert_true(s_done_us - r.t_us >= 1000000 - TICK_US && s_done_us - r.t_us <= 1200000,
		     "returned %lld us after the FF, want N_Bs = 1000 ms",
		     s_done_us - r.t_us);
	expect_silence(200, "after an N_Bs timeout");
}

/* Req. 4: N_Bs also runs after the last CF of a block. */
ZTEST(can_bus_003, test_10_no_fc_after_block_times_out)
{
	struct rx_rec r, last;
	size_t off = 6;
	uint8_t sn = 1;
	int ret;

	fill(30, 6);
	start_send(buf, 30);
	zassert_true(next_frame(&r, 500), "no First Frame");
	send_fc_after(5, 0x0, 1, 0);
	off = receive_cfs(off, 30, &sn, 1, &last);
	ret = finish_send(3000);
	zassert_equal(ret, -ETIMEDOUT, "no FC after the block: want -ETIMEDOUT, got %d", ret);
	zassert_true(s_done_us - last.t_us >= 1000000 - TICK_US &&
			     s_done_us - last.t_us <= 1200000,
		     "returned %lld us after the block's last CF, want 1000 ms",
		     s_done_us - last.t_us);
	expect_silence(200, "after an N_Bs timeout");
}

/* Req. 4 + 5: each Wait restarts N_Bs; 3 consecutive Waits are accepted. */
ZTEST(can_bus_003, test_11_three_waits_then_cts)
{
	struct rx_rec r;
	size_t off = 6;
	uint8_t sn = 1;

	fill(40, 8);
	start_send(buf, 40);
	zassert_true(next_frame(&r, 500), "no First Frame");
	for (int i = 0; i < 3; i++) {
		send_fc_after(700, 0x1, 0, 0);
		expect_silence(5, "while the receiver says Wait");
	}
	send_fc_after(700, 0x0, 0, 0);
	off = receive_cfs(off, 40, &sn, 0, NULL);
	zassert_equal(off, 40);
	zassert_equal(finish_send(1000), 0, "transfer after 3 Waits failed");
}

/* Req. 5: a 4th consecutive Wait aborts with -EBUSY. */
ZTEST(can_bus_003, test_12_fourth_wait_aborts)
{
	struct rx_rec r;
	int ret;

	fill(40, 10);
	start_send(buf, 40);
	zassert_true(next_frame(&r, 500), "no First Frame");
	for (int i = 0; i < 4; i++) {
		send_fc_after(100, 0x1, 0, 0);
	}
	ret = finish_send(300);
	zassert_equal(ret, -EBUSY, "4th Wait: want -EBUSY, got %d", ret);
	expect_silence(200, "after the transfer was aborted");
}

/* Req. 6: Overflow -> -EOVERFLOW, no CF. */
ZTEST(can_bus_003, test_13_overflow_aborts)
{
	struct rx_rec r;
	int ret;

	fill(40, 11);
	start_send(buf, 40);
	zassert_true(next_frame(&r, 500), "no First Frame");
	send_fc_after(5, 0x2, 0, 0);
	ret = finish_send(300);
	zassert_equal(ret, -EOVERFLOW, "Overflow: want -EOVERFLOW, got %d", ret);
	expect_silence(200, "after Overflow");
}

/* Req. 6: reserved flow status -> -EPROTO, no CF. */
ZTEST(can_bus_003, test_14_invalid_flow_status_aborts)
{
	struct rx_rec r;
	int ret;

	fill(40, 12);
	start_send(buf, 40);
	zassert_true(next_frame(&r, 500), "no First Frame");
	send_fc_after(5, 0x5, 0, 0);
	ret = finish_send(300);
	zassert_equal(ret, -EPROTO, "flow status 5: want -EPROTO, got %d", ret);
	expect_silence(200, "after an invalid flow status");
}

/* Bus setup + Req. 7: frames on other identifiers and non-FC frames on
 * 0x7E8 are ignored while waiting for Flow Control.
 */
ZTEST(can_bus_003, test_15_foreign_frames_ignored)
{
	static const uint8_t ovf[8] = {0x32, 0, 0, PAD, PAD, PAD, PAD, PAD};
	static const uint8_t sf[8] = {0x02, 0x10, 0x03, PAD, PAD, PAD, PAD, PAD};
	static const uint8_t cf[8] = {0x21, 1, 2, 3, 4, 5, 6, 7};
	struct rx_rec r;
	size_t off = 6;
	uint8_t sn = 1;

	fill(30, 13);
	start_send(buf, 30);
	zassert_true(next_frame(&r, 500), "no First Frame");
	k_msleep(5);
	send_raw(0x7E9, 0, ovf);             /* FC Overflow, other node */
	send_raw(0x7E8, CAN_FRAME_IDE, ovf); /* 29-bit id 0x7E8 */
	send_raw(FC_ID, 0, sf);              /* Single Frame on the FC id */
	send_raw(FC_ID, 0, cf);              /* Consecutive Frame on the FC id */
	expect_silence(50, "before any Flow Control");
	send_fc_after(5, 0x0, 0, 0);
	off = receive_cfs(off, 30, &sn, 0, NULL);
	zassert_equal(off, 30);
	zassert_equal(finish_send(1000), 0, "transfer failed after foreign frames");
}

/* Req. 7: a Flow Control left over from before the transfer is ignored. */
ZTEST(can_bus_003, test_16_stale_fc_before_transfer_ignored)
{
	struct rx_rec r;
	int ret;

	send_fc_after(0, 0x0, 0, 0);
	k_msleep(50);
	fill(30, 14);
	start_send(buf, 30);
	zassert_true(next_frame(&r, 500), "no First Frame");
	expect_silence(300, "although no Flow Control followed the First Frame");
	ret = finish_send(2000);
	zassert_equal(ret, -ETIMEDOUT, "stale FC used: want -ETIMEDOUT, got %d", ret);
}

/* Req. 7: a duplicate FC received while CFs are being sent is ignored; the
 * sender still waits for a new FC after the block.
 */
ZTEST(can_bus_003, test_17_duplicate_fc_mid_block_ignored)
{
	struct rx_rec r;
	size_t off = 6;
	uint8_t sn = 1;

	fill(34, 15); /* FF + 4 CFs */
	start_send(buf, 34);
	zassert_true(next_frame(&r, 500), "no First Frame");
	send_fc_after(5, 0x0, 2, 50);
	off = receive_cfs(off, 34, &sn, 1, NULL);
	send_fc_after(5, 0x0, 0, 0); /* duplicate, while STmin runs */
	off = receive_cfs(off, 34, &sn, 1, NULL);
	expect_silence(300, "after the block although only a duplicate FC was sent");
	send_fc_after(5, 0x0, 2, 50);
	off = receive_cfs(off, 34, &sn, 2, NULL);
	zassert_equal(off, 34);
	zassert_equal(finish_send(1000), 0, "transfer failed");
}

static void *setup(void)
{
	const struct can_filter answer_frames = {.id = TX_ID, .mask = CAN_STD_ID_MASK};

	zassert_true(device_is_ready(can_dev), "CAN controller not ready");
	zassert_ok(can_set_mode(can_dev, CAN_MODE_LOOPBACK));
	zassert_ok(can_start(can_dev));
	zassert_true(can_add_rx_filter(can_dev, on_answer_frame, NULL, &answer_frames) >= 0);
	zassert_ok(isotp_init(), "isotp_init() failed");
	return NULL;
}

static void before(void *f)
{
	ARG_UNUSED(f);
	k_msleep(20);
	k_msgq_purge(&rxq);
	rxq_overflow = 0;
}

static void after(void *f)
{
	ARG_UNUSED(f);
	/* never leave a sender running into the next test */
	if (!s_done) {
		k_thread_abort(&sender_thread);
	}
}

ZTEST_SUITE(can_bus_003, NULL, setup, before, after, NULL);
