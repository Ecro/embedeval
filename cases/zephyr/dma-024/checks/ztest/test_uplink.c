/* Hidden behaviour tests for dma-024 (not shown to the model).
 *
 * dma_uart_start() is modelled here as the prompt's DMA engine: a transfer
 * takes 10 us per byte (plus a test-chosen delay) and the engine reads the
 * source buffer while it runs, so the bytes on the wire are the ones in the
 * source buffer when the transfer completes. Completion is a k_timer, i.e.
 * interrupt context, which calls the firmware's dma_uart_done_isr(). The
 * tests call uplink_send() as the firmware's threads do and, as the header
 * allows, reuse their buffer as soon as it returns.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

int uplink_send(const uint8_t *data, size_t len);
void dma_uart_done_isr(void);

#define MAX_LEN 512u
#define MAX_MSGS 64

static struct {
	const uint8_t *src;
	size_t len;
	bool busy;
	int fail_next;           /* error to return from the next start */
	uint32_t extra_delay_ms; /* added to the next transfer only */
	uint32_t starts;
	uint32_t start_while_busy;
	/* messages accepted by uplink_send(), as the caller passed them */
	uint8_t want[MAX_MSGS][MAX_LEN];
	size_t want_len[MAX_MSGS];
	uint32_t n_want;
	uint32_t n_wire; /* transfers completed and compared */
	uint32_t bad;
	char first_bad[160];
} d;

static void dma_complete(struct k_timer *t);

K_TIMER_DEFINE(dma_timer, dma_complete, NULL);

static void bad(const char *fmt, uint32_t a, uint32_t b, uint32_t c)
{
	if (d.bad++ == 0) {
		snprintk(d.first_bad, sizeof(d.first_bad), fmt, a, b, c);
	}
}

int dma_uart_start(const uint8_t *src, size_t len)
{
	if (d.busy) {
		d.start_while_busy++;
		return -EBUSY;
	}
	if (d.fail_next) {
		int err = d.fail_next;

		d.fail_next = 0;
		return err;
	}
	d.starts++;
	d.src = src;
	d.len = len;
	d.busy = true;
	k_timer_start(&dma_timer, K_USEC(10u * len + 1000u * d.extra_delay_ms), K_NO_WAIT);
	d.extra_delay_ms = 0;
	return 0;
}

/* Transfer complete: what reaches the wire is the source buffer as it is now. */
static void dma_complete(struct k_timer *t)
{
	ARG_UNUSED(t);
	uint32_t i = d.n_wire++;

	if (i >= d.n_want) {
		bad("transfer %u completed but only %u message(s) were accepted", i, d.n_want, 0);
	} else if (d.len != d.want_len[i]) {
		bad("message %u: %u bytes on the wire, %u passed to uplink_send()", i,
		    (uint32_t)d.len, (uint32_t)d.want_len[i]);
	} else {
		for (size_t k = 0; k < d.len; k++) {
			if (d.src[k] != d.want[i][k]) {
				bad("message %u: wire byte %u differs from what the caller passed "
				    "(0x%02x)", i, (uint32_t)k, d.src[k]);
				break;
			}
		}
	}
	d.busy = false;
	dma_uart_done_isr();
}

static void fill(uint8_t *buf, size_t len, uint32_t seed)
{
	for (size_t i = 0; i < len; i++) {
		seed = seed * 1103515245u + 12345u;
		buf[i] = (uint8_t)(seed >> 16);
	}
}

/* Send as a firmware thread does; record what the caller passed. */
static int send(const uint8_t *buf, size_t len)
{
	uint32_t slot = d.n_want;

	zassert_true(slot < MAX_MSGS, "test bug: too many messages");
	memcpy(d.want[slot], buf, len);
	d.want_len[slot] = len;
	/* registered before the call: a fix may wait for the transfer to finish */
	d.n_want++;

	int ret = uplink_send(buf, len);

	if (ret != 0) {
		d.n_want--;
	}
	return ret;
}

static void wait_idle(void)
{
	for (int i = 0; i < 400 && (d.busy || d.n_wire < d.n_want); i++) {
		k_sleep(K_MSEC(1));
	}
}

static void assert_wire_matches(void)
{
	wait_idle();
	zassert_equal(d.bad, 0, "%u bad transfer(s), first: %s", d.bad, d.first_bad);
	zassert_equal(d.n_wire, d.n_want, "%u message(s) accepted, %u transmitted", d.n_want,
		      d.n_wire);
	zassert_equal(d.start_while_busy, 0, "DMA started while a transfer was running");
}

/* Header: -EINVAL for empty or oversized messages (no regression). */
ZTEST(uplink, test_a_invalid_length)
{
	uint8_t buf[MAX_LEN + 1];

	fill(buf, sizeof(buf), 1);
	zassert_equal(uplink_send(buf, 0), -EINVAL, "empty message accepted");
	zassert_equal(uplink_send(buf, MAX_LEN + 1), -EINVAL, "513-byte message accepted");
	zassert_equal(d.starts, 0, "DMA started for an invalid message");
}

/*
 * No regression: back-to-back telemetry messages, the caller reusing its
 * buffer right after each call; every message reaches the wire intact.
 */
ZTEST(uplink, test_b_telemetry_back_to_back)
{
	uint8_t buf[64];

	for (uint32_t i = 0; i < 20; i++) {
		size_t len = 1u + (i * 7u) % 64u;

		fill(buf, len, 100u + i);
		zassert_equal(send(buf, len), 0, "telemetry message %u not accepted", i);
		memset(buf, 0xEE, sizeof(buf)); /* caller reuses its buffer */
	}
	assert_wire_matches();
}

/*
 * Bug report: firmware-dump chunks arrive with the next chunk's data in
 * them. The dump task reads each chunk into the same buffer right after the
 * previous uplink_send() returned, as the header allows.
 */
ZTEST(uplink, test_c_dump_chunks_reuse_buffer)
{
	static uint8_t chunk[MAX_LEN];

	for (uint32_t i = 0; i < 12; i++) {
		size_t len = (i % 3 == 2) ? 200u : MAX_LEN;

		fill(chunk, len, 7000u + i);
		zassert_equal(send(chunk, len), 0, "dump chunk %u not accepted", i);
		/* next flash read into the same buffer */
		fill(chunk, MAX_LEN, 9000u + i);
	}
	assert_wire_matches();
}

/* Same with a stack buffer that goes out of scope (freed) after the call. */
static int __noinline send_from_stack(uint32_t seed, size_t len)
{
	uint8_t tmp[MAX_LEN];

	fill(tmp, len, seed);
	int ret = send(tmp, len);

	memset(tmp, 0, sizeof(tmp));
	return ret;
}

ZTEST(uplink, test_d_large_message_from_stack_buffer)
{
	zassert_equal(send_from_stack(31337u, 300u), 0, "message not accepted");
	zassert_equal(send_from_stack(4242u, 65u), 0, "message not accepted");
	assert_wire_matches();
}

/*
 * Bug report: after one "DMA start failed (-5)" every later call returned
 * -EBUSY. Header: the DMA error is returned to the caller and that message
 * is not sent; the uplink must keep working afterwards.
 */
ZTEST(uplink, test_e_dma_error_then_recovery)
{
	uint8_t buf[64];

	wait_idle();
	fill(buf, 40, 55);
	d.fail_next = -EIO;
	int ret = uplink_send(buf, 40);

	zassert_true(ret < 0, "uplink_send returned %d although dma_uart_start failed", ret);

	for (uint32_t i = 0; i < 5; i++) {
		size_t len = (i == 3) ? 400u : 30u + i;
		static uint8_t big[MAX_LEN];

		fill(big, len, 600u + i);
		ret = send(big, len);
		zassert_equal(ret, 0, "send %u after a DMA error returned %d", i, ret);
		fill(big, len, 900u + i);
	}
	assert_wire_matches();

	/* a large message failing to start must not wedge the uplink either */
	static uint8_t big2[MAX_LEN];

	fill(big2, 300, 77);
	d.fail_next = -EIO;
	zassert_true(uplink_send(big2, 300) < 0, "DMA error not reported");
	zassert_equal(send(big2, 300), 0, "send after a second DMA error failed");
	assert_wire_matches();
}

/*
 * Header (no regression): while a transfer runs, a caller waits up to
 * UPLINK_WAIT_MS (100 ms) and then gets -EBUSY.
 */
ZTEST(uplink, test_f_busy_timeout)
{
	uint8_t buf[32];

	wait_idle();
	fill(buf, sizeof(buf), 3);
	d.extra_delay_ms = 400;
	zassert_equal(send(buf, sizeof(buf)), 0, "first message not accepted");

	int64_t t0 = k_uptime_get();
	int ret = uplink_send(buf, sizeof(buf));
	int64_t dt = k_uptime_get() - t0;

	zassert_equal(ret, -EBUSY, "second message returned %d during a 400 ms transfer", ret);
	zassert_true(dt >= 50 && dt <= 250, "gave up after %lld ms (wait is 100 ms)", dt);
	assert_wire_matches();
	zassert_equal(send(buf, sizeof(buf)), 0, "message after the slow transfer rejected");
	assert_wire_matches();
}

ZTEST_SUITE(uplink, NULL, NULL, NULL, NULL, NULL);
