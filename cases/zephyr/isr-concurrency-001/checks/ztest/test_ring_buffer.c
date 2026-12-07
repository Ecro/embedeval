/* Hidden behaviour tests for isr-concurrency-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stdint.h>

void rb_init(void);
int rb_put(uint8_t byte);
int rb_get(uint8_t *byte);

#define MIN_CAPACITY 63
#define SANITY_LIMIT 4096

static void before(void *f)
{
	ARG_UNUSED(f);
	rb_init();
}

ZTEST(isr_rb_001, test_empty_after_init)
{
	uint8_t b;

	zassert_true(rb_get(&b) < 0, "get on an empty buffer must fail");
}

ZTEST(isr_rb_001, test_fifo_order)
{
	uint8_t b;

	for (int i = 0; i < 10; i++) {
		zassert_equal(rb_put((uint8_t)(i * 7)), 0);
	}
	for (int i = 0; i < 10; i++) {
		zassert_equal(rb_get(&b), 0);
		zassert_equal(b, (uint8_t)(i * 7), "item %d read %u", i, b);
	}
	zassert_true(rb_get(&b) < 0, "buffer must be empty after draining");
}

ZTEST(isr_rb_001, test_full_is_reported_and_nothing_overwritten)
{
	uint8_t b;
	int n = 0;

	while (n < SANITY_LIMIT && rb_put((uint8_t)n) == 0) {
		n++;
	}
	zassert_true(n < SANITY_LIMIT, "rb_put never reported full");
	zassert_true(n >= MIN_CAPACITY, "capacity %d < %d", n, MIN_CAPACITY);
	zassert_true(rb_put(0xEE) < 0, "put on a full buffer must keep failing");
	for (int i = 0; i < n; i++) {
		zassert_equal(rb_get(&b), 0, "item %d missing", i);
		zassert_equal(b, (uint8_t)i, "item %d read %u (overwritten?)", i, b);
	}
	zassert_true(rb_get(&b) < 0, "drained buffer must be empty");
}

ZTEST(isr_rb_001, test_wraparound)
{
	uint8_t b;
	uint8_t next_in = 0, next_out = 0;

	/* 40 rounds of 37 bytes: the indices wrap many times whatever the size */
	for (int round = 0; round < 40; round++) {
		for (int i = 0; i < 37; i++) {
			zassert_equal(rb_put(next_in++), 0, "round %d put %d", round, i);
		}
		for (int i = 0; i < 37; i++) {
			zassert_equal(rb_get(&b), 0, "round %d get %d", round, i);
			zassert_equal(b, next_out, "round %d: read %u want %u", round, b,
				      next_out);
			next_out++;
		}
	}
}

/* Producer in a real ISR (k_timer expiry), consumer in this thread. */
#define ISR_ITEMS 400
static volatile int produced, put_failures, not_in_isr;

static void producer_isr(struct k_timer *t)
{
	ARG_UNUSED(t);
	if (!k_is_in_isr()) {
		not_in_isr++;
	}
	for (int i = 0; i < 4 && produced < ISR_ITEMS; i++) {
		if (rb_put((uint8_t)produced) == 0) {
			produced++;
		} else {
			put_failures++;
			return;
		}
	}
}

K_TIMER_DEFINE(producer_timer, producer_isr, NULL);

ZTEST(isr_rb_001, test_isr_producer_thread_consumer)
{
	uint8_t b;
	int consumed = 0;
	int64_t deadline = k_uptime_get() + 3000;

	produced = put_failures = not_in_isr = 0;
	k_timer_start(&producer_timer, K_MSEC(1), K_MSEC(1));
	while (consumed < ISR_ITEMS && k_uptime_get() < deadline) {
		while (rb_get(&b) == 0) {
			zassert_equal(b, (uint8_t)consumed, "item %d read %u", consumed,
				      b);
			consumed++;
		}
		k_sleep(K_USEC(200));
	}
	k_timer_stop(&producer_timer);
	zassert_equal(not_in_isr, 0, "timer expiry was not in ISR context");
	zassert_equal(put_failures, 0, "buffer reported full while being drained");
	zassert_equal(consumed, ISR_ITEMS, "consumed %d of %d", consumed, ISR_ITEMS);
}

ZTEST_SUITE(isr_rb_001, NULL, NULL, before, NULL, NULL);
