/* Hidden behaviour tests for uart-023 (not shown to the model).
 *
 * The platform UART is modelled here: uart_hw_put() is the wire, and the
 * test plays the transmitter, calling the firmware's uart_tx_isr() once per
 * byte slot while the TX-empty interrupt is enabled ("pump"). Not pumping is
 * the host holding CTS low. Every frame uart_tx_write() accepts is appended
 * to an expected-byte queue; every byte on the wire must be the next expected
 * byte, and once the transmitter has drained the ring every accepted byte
 * must have been sent.
 */
#include <zephyr/ztest.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

int uart_tx_write(const uint8_t *data, size_t len);
void uart_tx_isr(void);

#define EXPECT_SIZE 8192u /* more than any ring the fix could reasonably use */

static struct {
	bool irq_en;
	uint8_t expect[EXPECT_SIZE];
	uint32_t exp_head, exp_tail; /* queue of accepted, not yet sent bytes */
	uint32_t sent;
	uint32_t bad;
	char first_bad[160];
} u;

static uint32_t rng_state = 0x2545F491u;

static uint32_t rnd(void)
{
	rng_state ^= rng_state << 13;
	rng_state ^= rng_state >> 17;
	rng_state ^= rng_state << 5;
	return rng_state;
}

void uart_hw_tx_irq_enable(bool enable)
{
	u.irq_en = enable;
}

void uart_hw_put(uint8_t byte)
{
	if (u.exp_tail == u.exp_head) {
		if (u.bad++ == 0) {
			snprintk(u.first_bad, sizeof(u.first_bad),
				 "byte 0x%02x sent after all %u accepted bytes were already sent",
				 byte, u.sent);
		}
	} else {
		uint8_t want = u.expect[u.exp_tail % EXPECT_SIZE];

		if (byte != want && u.bad++ == 0) {
			snprintk(u.first_bad, sizeof(u.first_bad),
				 "wire byte %u is 0x%02x, the accepted frames say 0x%02x", u.sent,
				 byte, want);
		}
		u.exp_tail++;
	}
	u.sent++;
}

/* The transmitter takes up to n bytes (one TX-empty interrupt per byte). */
static void pump(uint32_t n)
{
	while (n-- > 0 && u.irq_en) {
		uart_tx_isr();
	}
}

/* Let the transmitter run until the driver switches the interrupt off. */
static void drain(void)
{
	pump(4u * EXPECT_SIZE);
}

static int write_frame(const uint8_t *data, size_t len)
{
	int ret = uart_tx_write(data, len);

	if (ret == 0) {
		for (size_t i = 0; i < len; i++) {
			u.expect[u.exp_head++ % EXPECT_SIZE] = data[i];
		}
	}
	return ret;
}

static void fill(uint8_t *buf, size_t len)
{
	for (size_t i = 0; i < len; i++) {
		buf[i] = (uint8_t)rnd();
	}
}

#define assert_wire_ok()                                                                    \
	zassert_equal(u.bad, 0, "%u wrong byte(s) on the wire, first: %s", u.bad, u.first_bad)

static void assert_all_sent(void)
{
	assert_wire_ok();
	zassert_false(u.irq_en, "TX interrupt still enabled after the ring was drained");
	zassert_equal(u.exp_head, u.exp_tail,
		      "%u accepted byte(s) never sent (transmitter idle, interrupt off)",
		      u.exp_head - u.exp_tail);
}

/* File header: rejects empty frames with -EINVAL. */
ZTEST(uart_tx, test_a_invalid_arguments)
{
	uint8_t b = 0;

	zassert_equal(uart_tx_write(&b, 0), -EINVAL, "empty frame not rejected");
	zassert_false(u.irq_en, "TX interrupt enabled by a rejected write");
}

/*
 * No regression: frames are queued, sent in order, byte for byte, while the
 * transmitter drains in parallel; one frame straddles the end of the ring.
 * (Runs on a fresh ring: 52 frames of 20 bytes, none ending exactly at 1024.)
 */
ZTEST(uart_tx, test_b_frames_in_order)
{
	uint8_t buf[20];

	for (int i = 0; i < 52; i++) {
		fill(buf, sizeof(buf));
		zassert_equal(write_frame(buf, sizeof(buf)), 0, "frame %d rejected", i);
		pump(15);
	}
	drain();
	assert_all_sent();
}

/*
 * Bug report: one frame in about a thousand is followed by a burst of stale
 * bytes. Thousands of frames of every length 1..64 with the transmitter
 * running at varying speed: every accepted frame must come out intact, in
 * order, with nothing else in between.
 */
ZTEST(uart_tx, test_c_long_random_traffic)
{
	uint8_t buf[64];

	for (int i = 0; i < 20000; i++) {
		size_t len = 1u + rnd() % 64u;
		int tries = 0;

		fill(buf, len);
		while (write_frame(buf, len) == -EAGAIN) {
			zassert_true(++tries < 100, "frame %d of %u bytes never accepted", i,
				     (unsigned int)len);
			pump(64);
		}
		pump(rnd() % 80u);
		if (u.bad) {
			break;
		}
	}
	drain();
	assert_all_sent();
}

/*
 * Bug report: when the host holds CTS for a while, output is lost. With the
 * transmitter stalled, producers fill the ring to the last byte it accepts
 * (offering ever shorter frames after each -EAGAIN); when CTS returns, every
 * accepted byte must go out. Repeated at several ring positions.
 */
ZTEST(uart_tx, test_d_flow_control_stall_fills_ring)
{
	uint8_t buf[48];

	for (int round = 0; round < 6; round++) {
		/* move the ring position */
		fill(buf, 7u + 5u * (uint32_t)round);
		zassert_equal(write_frame(buf, 7u + 5u * (uint32_t)round), 0, "frame rejected");
		drain();

		uint32_t queued = 0;
		size_t len = sizeof(buf);

		while (len > 0) {
			fill(buf, len);
			if (write_frame(buf, len) == 0) {
				queued += len;
			} else {
				len--;
			}
			zassert_true(queued <= EXPECT_SIZE / 2, "ring never reported full");
		}
		zassert_true(queued >= 1023u, "only %u bytes accepted before the ring was full",
			     queued);
		zassert_true(u.irq_en, "TX interrupt not enabled with data queued");
		drain();
		assert_all_sent();
	}
}

ZTEST_SUITE(uart_tx, NULL, NULL, NULL, NULL, NULL);
