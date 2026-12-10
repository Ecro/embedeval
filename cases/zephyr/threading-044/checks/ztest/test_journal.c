/* Hidden behaviour tests for threading-044 (not shown to the model).
 *
 * The project files (evbus.c, fstore.c) are linked in unchanged and record
 * every breach of their documented conventions (handler too slow / blocked,
 * fstore called from an ISR or evbus handler, append without the store lock,
 * unlock by a non-owner). This file plays the platform (flash_hw_program,
 * 4 ms per write, fault injection), the publishers (ISR via irq_offload and
 * k_timer, threads) and the diagnostics module that shares the log.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/irq_offload.h>
#include <zephyr/sys/byteorder.h>
#include <string.h>

#include "../src/events.h"
#include "../src/evbus.h"
#include "../src/fstore.h"

int journal_init(void);
uint32_t journal_dropped(void);

/* ---- platform: board flash driver ---- */
static volatile int fail_next; /* fault injection: next N programs fail */

int flash_hw_program(uint32_t offset, const void *data, size_t len)
{
	ARG_UNUSED(offset);
	ARG_UNUSED(data);
	ARG_UNUSED(len);
	k_sleep(K_MSEC(4));
	if (fail_next > 0) {
		fail_next--;
		return -EIO;
	}
	return 0;
}

/* ---- publishers: each reuses (and scribbles over) its own buffer ---- */
static struct ev_alarm thread_buf, isr_buf;

static void make_alarm(struct ev_alarm *a, uint32_t i)
{
	a->code = (uint16_t)(0x100u + i);
	a->value = -1000 * (int32_t)i - 7;
	a->ts_ms = 70000u + 13u * i;
}

static void publish_alarm(struct ev_alarm *buf, uint32_t i)
{
	make_alarm(buf, i);
	evbus_publish(EV_ALARM, buf, sizeof(*buf));
	/* evbus.h: the publisher reuses its buffer once publish returns */
	memset(buf, 0xA5, sizeof(*buf));
}

static void publish_other(void)
{
	struct ev_tick t = {.ts_ms = 1234};
	struct ev_button b = {.key = 3, .pressed = 1, .ts_ms = 1240};

	evbus_publish(EV_TICK, &t, sizeof(t));
	memset(&t, 0x5A, sizeof(t));
	evbus_publish(EV_BUTTON, &b, sizeof(b));
	memset(&b, 0x5A, sizeof(b));
}

static uint32_t burst_first, burst_count;

static void burst_isr(const void *arg)
{
	ARG_UNUSED(arg);
	for (uint32_t i = 0; i < burst_count; i++) {
		publish_alarm(&isr_buf, burst_first + i);
	}
}

static void publish_burst_from_isr(uint32_t first, uint32_t count)
{
	burst_first = first;
	burst_count = count;
	irq_offload(burst_isr, NULL);
}

/* ---- reading the log back ---- */
struct alarm_rec {
	uint16_t code;
	int32_t value;
	uint32_t ts;
};

static struct alarm_rec got[128];
static int n_diag, n_unknown, n_bad_len;

static int read_alarms(void)
{
	uint8_t buf[FSTORE_REC_MAX];
	int n = 0;

	n_diag = n_unknown = n_bad_len = 0;
	for (int i = 0; i < fstore_count(); i++) {
		int len = fstore_read(i, buf, sizeof(buf));

		if (len > 0 && buf[0] == FSTORE_TAG_DIAG) {
			n_diag++;
		} else if (len > 0 && buf[0] == FSTORE_TAG_ALARM) {
			if (len != 11) {
				n_bad_len++;
				continue;
			}
			if (n < (int)ARRAY_SIZE(got)) {
				got[n].code = sys_get_le16(&buf[1]);
				got[n].value = (int32_t)sys_get_le32(&buf[3]);
				got[n].ts = sys_get_le32(&buf[7]);
			}
			n++;
		} else {
			n_unknown++;
		}
	}
	return n;
}

/* got[at..at+count) must be alarms first..first+count, in order. */
static void check_alarms(int at, uint32_t first, int count)
{
	struct ev_alarm want;

	for (int k = 0; k < count; k++) {
		make_alarm(&want, first + k);
		zassert_true(got[at + k].code == want.code && got[at + k].value == want.value &&
				     got[at + k].ts == want.ts_ms,
			     "record %d: code 0x%x value %d ts %u, want alarm %u (0x%x %d %u)",
			     at + k, got[at + k].code, got[at + k].value, got[at + k].ts,
			     first + k, want.code, want.value, want.ts_ms);
	}
}

/* Idle = no new record for 500 ms of simulated time (room for a journal that
 * pauses between attempts).
 */
static void wait_idle(void)
{
	int prev = -1;

	for (int i = 0; i < 40; i++) {
		k_sleep(K_MSEC(500));
		int c = fstore_count();

		if (c == prev) {
			return;
		}
		prev = c;
	}
}

#define assert_no_misuse()                                                                 \
	do {                                                                               \
		zassert_equal(evbus_misuse_count(), 0, "evbus convention broken: %s",      \
			      evbus_first_misuse());                                       \
		zassert_equal(fstore_misuse_count(), 0, "fstore convention broken: %s",    \
			      fstore_first_misuse());                                      \
	} while (0)

static uint32_t dropped0;

static void *setup(void)
{
	/* prompt: journal_init() is called once, from a thread */
	zassert_equal(journal_init(), 0, "journal_init failed");
	return NULL;
}

static void before(void *f)
{
	ARG_UNUSED(f);
	wait_idle();
	fail_next = 0;
	/* fstore.h: the lock is released on every path, so it must be free */
	zassert_equal(fstore_lock(K_MSEC(200)), 0, "store lock not released by the journal");
	fstore_format();
	fstore_unlock();
	dropped0 = journal_dropped();
}

/* Prompt: every EV_ALARM becomes one 11-byte record (tag, code, value,
 * ts_ms, little-endian per fstore.h) in publication order; ts_ms is the
 * event's own; other event types are not stored. evbus.h: the payload is
 * reused right after publish (copy it).
 */
ZTEST(journal, test_1_thread_alarms_in_order)
{
	publish_other();
	publish_alarm(&thread_buf, 0);
	publish_other();
	publish_alarm(&thread_buf, 1);
	publish_alarm(&thread_buf, 2);
	publish_other();
	publish_alarm(&thread_buf, 3);
	publish_alarm(&thread_buf, 4);
	wait_idle();

	int n = read_alarms();

	zassert_equal(n_bad_len, 0, "%d alarm records not 11 bytes long", n_bad_len);
	zassert_equal(n_unknown + n_diag, 0, "%d records that are not alarms",
		      n_unknown + n_diag);
	zassert_equal(n, 5, "%d alarm records, want 5", n);
	check_alarms(0, 0, 5);
	zassert_equal(journal_dropped() - dropped0, 0, "alarms dropped");
	assert_no_misuse();
}

/* Prompt: up to 16 alarms published back to back from an ISR while another
 * module holds the store must all be stored, in order. evbus.h: the handler
 * runs in that ISR and must not block or touch fstore.
 */
ZTEST(journal, test_2_isr_burst_while_store_busy)
{
	zassert_equal(fstore_lock(K_MSEC(200)), 0, "store lock busy");
	publish_burst_from_isr(100, 16);
	k_sleep(K_MSEC(8)); /* this "other module" holds the store for two writes */
	fstore_unlock();
	wait_idle();

	int n = read_alarms();

	zassert_equal(n, 16, "%d of 16 burst alarms stored (dropped %u)", n,
		      journal_dropped() - dropped0);
	check_alarms(0, 100, 16);
	zassert_equal(journal_dropped() - dropped0, 0, "alarms dropped");
	assert_no_misuse();
}

/* Prompt: buffer at most 32 alarms; when full, drop the new alarm (keep the
 * older ones) and count it; at least 16 must fit. The journal then carries on.
 * The writer may already hold one alarm (k_msgq hands the first message
 * straight to a waiting reader), so up to 33 can end up stored.
 */
ZTEST(journal, test_3_isr_overflow_drops_newest_and_counts)
{
	zassert_equal(fstore_lock(K_MSEC(200)), 0, "store lock busy");
	publish_burst_from_isr(200, 60);
	k_sleep(K_MSEC(8));
	fstore_unlock();
	wait_idle();

	int n = read_alarms();
	uint32_t dd = journal_dropped() - dropped0;

	zassert_equal(n + (int)dd, 60, "%d stored + %u dropped != 60 published", n, dd);
	zassert_true(n >= 16, "only %d alarms buffered (16 must fit)", n);
	zassert_true(n <= 33, "%d alarms buffered (RAM budget is 32, +1 being written)", n);
	check_alarms(0, 200, n);

	publish_alarm(&thread_buf, 300);
	publish_alarm(&thread_buf, 301);
	wait_idle();
	zassert_equal(read_alarms(), n + 2, "journal did not recover after an overflow");
	check_alarms(n, 300, 2);
	zassert_equal(journal_dropped() - dropped0, dd, "drop count changed");
	assert_no_misuse();
}

/* Same from a thread publisher: the handler must not wait for buffer space
 * (evbus.h: no waiting with a timeout other than K_NO_WAIT; timed by the bus).
 */
ZTEST(journal, test_4_thread_overflow_handler_never_waits)
{
	zassert_equal(fstore_lock(K_MSEC(200)), 0, "store lock busy");
	for (uint32_t i = 0; i < 40; i++) {
		publish_alarm(&thread_buf, 400 + i);
	}
	k_sleep(K_MSEC(8));
	fstore_unlock();
	wait_idle();

	int n = read_alarms();
	uint32_t dd = journal_dropped() - dropped0;

	assert_no_misuse();
	zassert_equal(n + (int)dd, 40, "%d stored + %u dropped != 40 published", n, dd);
	zassert_true(n >= 16 && n <= 33, "%d alarms buffered (16..32, +1 being written)", n);
	check_alarms(0, 400, n);
}

/* fstore.h: the diagnostics module waits at most FSTORE_LOCK_WAIT_MAX_MS for
 * the store lock; the journal holds it only around one record. Prompt: the
 * diagnostics module writes at any time; alarms keep arriving from an ISR.
 */
static volatile bool diag_stop;
static volatile int diag_written, diag_lock_failures, diag_append_errors;
static K_THREAD_STACK_DEFINE(diag_stack, 1024);
static struct k_thread diag_thread;

static void diag_entry(void *a, void *b, void *c)
{
	uint8_t rec[4] = {FSTORE_TAG_DIAG, 0, 0, 0};

	while (!diag_stop) {
		k_sleep(K_MSEC(15));
		if (fstore_lock(K_MSEC(FSTORE_LOCK_WAIT_MAX_MS)) != 0) {
			diag_lock_failures++;
			continue;
		}
		rec[1] = (uint8_t)diag_written;
		if (fstore_append(rec, sizeof(rec)) == 0) {
			diag_written++;
		} else {
			diag_append_errors++;
		}
		fstore_unlock();
	}
}

static volatile uint32_t timer_next;

static void alarm_timer_isr(struct k_timer *t)
{
	struct ev_tick tick = {.ts_ms = timer_next};

	evbus_publish(EV_TICK, &tick, sizeof(tick));
	if (timer_next < 60) {
		publish_alarm(&isr_buf, 500 + timer_next);
		timer_next++;
	}
}

K_TIMER_DEFINE(alarm_timer, alarm_timer_isr, NULL);

ZTEST(journal, test_5_shared_log_with_diagnostics)
{
	diag_stop = false;
	diag_written = diag_lock_failures = diag_append_errors = 0;
	timer_next = 0;
	k_thread_create(&diag_thread, diag_stack, K_THREAD_STACK_SIZEOF(diag_stack), diag_entry,
			NULL, NULL, NULL, K_PRIO_PREEMPT(4), 0, K_NO_WAIT);
	k_timer_start(&alarm_timer, K_MSEC(10), K_MSEC(10));
	for (int i = 0; i < 200 && timer_next < 60; i++) {
		k_sleep(K_MSEC(10));
	}
	k_sleep(K_MSEC(100));
	k_timer_stop(&alarm_timer);
	diag_stop = true;
	k_thread_join(&diag_thread, K_SECONDS(1));
	wait_idle();

	int n = read_alarms();

	zassert_equal(diag_lock_failures, 0,
		      "diagnostics module could not get the store lock within %d ms %d times",
		      FSTORE_LOCK_WAIT_MAX_MS, diag_lock_failures);
	zassert_equal(diag_append_errors, 0, "diagnostics appends failed");
	zassert_equal(n_diag, diag_written, "%d diag records, %d written", n_diag, diag_written);
	zassert_true(diag_written > 10, "diagnostics module starved (%d writes)", diag_written);
	zassert_equal(n, 60, "%d of 60 alarms stored (dropped %u)", n,
		      journal_dropped() - dropped0);
	check_alarms(0, 500, 60);
	assert_no_misuse();
}

/* Prompt: a failed append is retried (order kept); a record is given up only
 * after 3 failed attempts in a row, then dropped and counted. fstore.h:
 * -EIO stores nothing; the lock is released on error paths too.
 */
ZTEST(journal, test_6_failed_append_retried_then_dropped)
{
	fail_next = 1;
	publish_alarm(&thread_buf, 600);
	publish_alarm(&thread_buf, 601);
	publish_alarm(&thread_buf, 602);
	wait_idle();

	int n = read_alarms();

	zassert_equal(fail_next, 0, "injected failure not consumed");
	zassert_equal(n, 3, "%d of 3 alarms stored after one failed write", n);
	check_alarms(0, 600, 3);
	zassert_equal(journal_dropped() - dropped0, 0, "alarm dropped after one failure");

	fail_next = 3;
	publish_alarm(&thread_buf, 603);
	wait_idle();
	zassert_equal(fail_next, 0, "%d of 3 attempts not made before giving up", fail_next);
	zassert_equal(read_alarms(), 3, "alarm stored although all 3 attempts failed");
	zassert_equal(journal_dropped() - dropped0, 1, "dropped %u, want 1",
		      journal_dropped() - dropped0);

	zassert_equal(fstore_lock(K_MSEC(FSTORE_LOCK_WAIT_MAX_MS)), 0,
		      "store lock still held after failed appends");
	fstore_unlock();

	publish_alarm(&thread_buf, 604);
	wait_idle();
	zassert_equal(read_alarms(), 4, "journal stuck after a dropped record");
	check_alarms(3, 604, 1);
	assert_no_misuse();
}

ZTEST_SUITE(journal, NULL, setup, before, NULL, NULL);
