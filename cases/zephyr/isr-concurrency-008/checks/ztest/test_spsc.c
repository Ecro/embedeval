/* Hidden behaviour tests for isr-concurrency-008 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <string.h>

/* The submission's queue type is opaque here: only its address is used. */
struct spsc_queue;
extern struct spsc_queue spsc_q;
int spsc_push(struct spsc_queue *q, uint8_t val);
int spsc_pop(struct spsc_queue *q, uint8_t *val);

#define SANITY_LIMIT 4096

static void drain(void)
{
	uint8_t b;
	int n = 0;

	while (n++ < SANITY_LIMIT && spsc_pop(&spsc_q, &b) == 0) {
	}
}

static void before(void *f)
{
	ARG_UNUSED(f);
	drain();
}

ZTEST(spsc, test_1_empty_pop_fails)
{
	uint8_t b;

	zassert_equal(spsc_pop(&spsc_q, &b), -1, "pop on an empty queue must return -1");
}

ZTEST(spsc, test_2_fifo_order)
{
	uint8_t b;

	for (int i = 0; i < 5; i++) {
		zassert_equal(spsc_push(&spsc_q, (uint8_t)(0xA0 + i)), 0);
	}
	for (int i = 0; i < 5; i++) {
		zassert_equal(spsc_pop(&spsc_q, &b), 0, "item %d missing", i);
		zassert_equal(b, 0xA0 + i, "item %d read 0x%02x", i, b);
	}
	zassert_equal(spsc_pop(&spsc_q, &b), -1, "queue must be empty after draining");
}

ZTEST(spsc, test_3_full_at_power_of_two_nothing_overwritten)
{
	uint8_t b;
	int n = 0;

	while (n < SANITY_LIMIT && spsc_push(&spsc_q, (uint8_t)n) == 0) {
		n++;
	}
	zassert_true(n < SANITY_LIMIT, "spsc_push never reported full");
	zassert_true(n >= 2 && (n & (n - 1)) == 0, "holds %d items, not a power of 2", n);
	zassert_equal(spsc_push(&spsc_q, 0xEE), -1, "push on a full queue must return -1");
	for (int i = 0; i < n; i++) {
		zassert_equal(spsc_pop(&spsc_q, &b), 0, "item %d missing", i);
		zassert_equal(b, (uint8_t)i, "item %d read %u (overwritten?)", i, b);
	}
	zassert_equal(spsc_pop(&spsc_q, &b), -1, "drained queue must be empty");
}

ZTEST(spsc, test_4_wraparound)
{
	uint8_t b, in = 0, out = 0;

	/* 300 rounds of 3: the indices pass every slot many times */
	for (int round = 0; round < 300; round++) {
		for (int i = 0; i < 3; i++) {
			zassert_equal(spsc_push(&spsc_q, in++), 0, "round %d push %d", round, i);
		}
		for (int i = 0; i < 3; i++) {
			zassert_equal(spsc_pop(&spsc_q, &b), 0, "round %d pop %d", round, i);
			zassert_equal(b, out, "round %d: read %u want %u", round, b, out);
			out++;
		}
	}
}

/* Producer in a real ISR (k_timer expiry), consumer in this thread. */
#define ISR_ITEMS 300
static volatile int produced;
static volatile bool outside_isr;

static void producer_isr(struct k_timer *t)
{
	if (!k_is_in_isr()) {
		outside_isr = true;
	}
	/* push until full or done; a full queue just retries next tick */
	while (produced < ISR_ITEMS && spsc_push(&spsc_q, (uint8_t)produced) == 0) {
		produced++;
	}
	if (produced >= ISR_ITEMS) {
		k_timer_stop(t);
	}
}

K_TIMER_DEFINE(producer_timer, producer_isr, NULL);

ZTEST(spsc, test_5_isr_producer_thread_consumer)
{
	uint8_t b;
	int got = 0;
	int64_t deadline = k_uptime_get() + 5000;

	k_timer_start(&producer_timer, K_MSEC(1), K_MSEC(1));
	while (got < ISR_ITEMS && k_uptime_get() < deadline) {
		if (spsc_pop(&spsc_q, &b) == 0) {
			zassert_equal(b, (uint8_t)got, "item %d read %u", got, b);
			got++;
		} else {
			k_msleep(1);
		}
	}
	k_timer_stop(&producer_timer);
	zassert_false(outside_isr, "timer callback did not run in ISR context");
	zassert_equal(got, ISR_ITEMS, "consumed %d of %d items", got, ISR_ITEMS);
}

ZTEST_SUITE(spsc, NULL, NULL, before, NULL, NULL);
