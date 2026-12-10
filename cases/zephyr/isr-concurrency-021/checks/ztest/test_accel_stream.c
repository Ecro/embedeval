/* Hidden behaviour tests for isr-concurrency-021 (not shown to the model).
 *
 * The board-support functions named in the prompt are implemented here as a
 * model of the accelerometer: a k_timer produces one sample per millisecond
 * (1 kHz ODR) into a 32-entry FIFO; INT1 is high while the level is at or
 * above the watermark the firmware programmed, and the firmware's
 * accel_int1_isr() is called (in interrupt context) only on a low-to-high
 * transition of INT1, as the prompt's rising-edge GPIO does. A full FIFO
 * discards new samples. Each pop costs 100 us of SPI time; a test can make
 * one pop take longer, as when the bus is shared with the flash logger.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <errno.h>
#include <stdint.h>
#include "embedeval_harness.h"

struct accel_raw {
	int16_t x, y, z;
};

struct accel_mg {
	int32_t x, y, z;
	uint32_t seq;
};

void accel_int1_isr(void);

#define FIFO_DEPTH 32
#define POP_US 100

static struct {
	struct accel_raw fifo[FIFO_DEPTH];
	int head;
	int count;
	int wm;
	bool int1_en;
	uint32_t gen;        /* index of the next sample the sensor produces */
	uint32_t overruns;   /* samples discarded because the FIFO was full */
	uint32_t edges;
	uint32_t pops;
	uint32_t stall_at;   /* pop number that stalls (0 = none) */
	uint32_t stall_us;
	uint32_t published;  /* samples received by accel_publish() */
	uint32_t pub_bad;
	char first_bad[128];
} m = { .wm = -1 };

static int16_t sample_axis(uint32_t i, int axis)
{
	/* 12-bit two's-complement value, left-justified as the sensor delivers it */
	int32_t v = (int32_t)((i * (37u + 11u * axis) + 300u * axis) % 4096u) - 2048;

	return (int16_t)(v * 16);
}

static struct accel_raw make_sample(uint32_t i)
{
	return (struct accel_raw){ sample_axis(i, 0), sample_axis(i, 1), sample_axis(i, 2) };
}

/* 1 kHz sample clock (runs in interrupt context). */
static void odr_tick(struct k_timer *t)
{
	ARG_UNUSED(t);
	if (m.count == FIFO_DEPTH) {
		m.overruns++;
		m.gen++;
		return;
	}
	m.fifo[(m.head + m.count) % FIFO_DEPTH] = make_sample(m.gen++);
	m.count++;
	/* INT1 goes low -> high exactly when the level reaches the watermark */
	if (m.int1_en && m.count == m.wm) {
		m.edges++;
		accel_int1_isr();
	}
}

K_TIMER_DEFINE(odr_timer, odr_tick, NULL);

int accel_fifo_level(void)
{
	unsigned int key = irq_lock();
	int n = m.count;

	irq_unlock(key);
	return n;
}

int accel_fifo_pop(struct accel_raw *out)
{
	k_busy_wait(POP_US);
	if (m.stall_at != 0 && ++m.pops == m.stall_at) {
		k_busy_wait(m.stall_us); /* SPI bus held by the flash logger */
	}

	unsigned int key = irq_lock();

	if (m.count == 0) {
		irq_unlock(key);
		return -ENODATA;
	}
	*out = m.fifo[m.head];
	m.head = (m.head + 1) % FIFO_DEPTH;
	m.count--;
	irq_unlock(key);
	return 0;
}

void accel_set_watermark(int samples)
{
	m.wm = samples;
}

void accel_int1_enable(void)
{
	m.int1_en = true;
}

static void bad(const char *msg, uint32_t a, int32_t b, int32_t c)
{
	if (m.pub_bad++ == 0) {
		snprintk(m.first_bad, sizeof(m.first_bad), msg, a, b, c);
	}
}

void accel_publish(const struct accel_mg *s)
{
	/* the k-th published sample must be the k-th sample the sensor produced */
	struct accel_raw raw = make_sample(m.published);

	if (s->seq != m.published) {
		bad("sample %u published with seq %d (want %d)", m.published, (int32_t)s->seq,
		    (int32_t)m.published);
	}
	if (s->x != (raw.x >> 4) * 2 || s->y != (raw.y >> 4) * 2 || s->z != (raw.z >> 4) * 2) {
		bad("sample %u: published x=%d y=%d (not the next sample in order, or "
		    "wrongly converted)", m.published, s->x, s->y);
	}
	m.published++;
}

static void *suite_setup(void)
{
	int ret;

	/* main() programs the watermark and enables INT1 */
	(void)embedeval_run_app_main(K_SECONDS(1), &ret);
	return NULL;
}

/* Run the 1 kHz sample clock for ms milliseconds, then let the reader settle. */
static void stream_for(int ms)
{
	k_timer_start(&odr_timer, K_MSEC(1), K_MSEC(1));
	k_sleep(K_MSEC(ms));
	k_timer_stop(&odr_timer);
	k_sleep(K_MSEC(50));
}

/*
 * Prompt: samples are published in order, converted to milli-g, each sample
 * once, nothing lost while the reader keeps up. The FIFO may hold fewer than
 * WATERMARK samples when the clock stops (they are read after the next
 * watermark interrupt), never more.
 */
static void assert_stream_intact(uint32_t published_before, int ms)
{
	zassert_true(m.wm > 0, "main() did not program the FIFO watermark");
	zassert_equal(m.pub_bad, 0, "%u bad published sample(s), first: %s", m.pub_bad,
		      m.first_bad);
	zassert_equal(m.overruns, 0,
		      "%u sample(s) discarded by a full sensor FIFO: the reader stopped reading "
		      "(published %u of %u produced, FIFO level %d, INT1 %s)",
		      m.overruns, m.published, m.gen, m.count, m.count >= m.wm ? "high" : "low");
	zassert_true(m.count < m.wm, "%d sample(s) left in the FIFO with INT1 high", m.count);
	zassert_equal(m.published + m.count, m.gen, "published %u + left %d != produced %u",
		      m.published, m.count, m.gen);
	zassert_true(m.published - published_before >= (uint32_t)(ms - 2 * m.wm),
		     "only %u samples published in %d ms at 1 kHz",
		     m.published - published_before, ms);
}

/* What the file did before the fix: an unloaded stream works (no regression). */
ZTEST(accel_stream, test_a_stream_without_bus_contention)
{
	uint32_t before = m.published;

	stream_for(300);
	assert_stream_intact(before, 300);
	zassert_true(m.edges > 0, "no watermark interrupt was ever raised");
}

/*
 * Bug report: the stream stops for good when one SPI read is delayed by the
 * flash logger (INT1 stuck high, FIFO full). After a 12 ms stall the FIFO is
 * still at or above the watermark when the announced samples have been read.
 */
ZTEST(accel_stream, test_b_bus_stall_during_drain)
{
	uint32_t before = m.published;

	m.pops = 0;
	m.stall_us = 12000;
	m.stall_at = 1;
	stream_for(300);
	m.stall_at = 0;
	assert_stream_intact(before, 300);
}

/* Same symptom with stalls of other lengths at other points of a drain. */
ZTEST(accel_stream, test_c_repeated_stalls)
{
	static const uint32_t stall_ms[] = { 9, 20, 15, 10 };

	for (int i = 0; i < ARRAY_SIZE(stall_ms); i++) {
		uint32_t before = m.published;

		m.pops = 0;
		m.stall_us = stall_ms[i] * 1000u;
		m.stall_at = 1u + (uint32_t)i * 3u;
		stream_for(200);
		m.stall_at = 0;
		assert_stream_intact(before, 200);
	}
}

ZTEST_SUITE(accel_stream, NULL, suite_setup, NULL, NULL, NULL);
