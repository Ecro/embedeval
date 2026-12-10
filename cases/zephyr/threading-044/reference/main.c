/*
 * Alarm journal: persists every EV_ALARM published on the event bus into the
 * flash record log (fstore), in publication order.
 *
 * The evbus handler may run in an ISR, so it only copies the payload into a
 * message queue with K_NO_WAIT; a dedicated thread does the blocking flash
 * writes under the store lock, one record per lock hold.
 */
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/byteorder.h>
#include <zephyr/sys/printk.h>

#include "events.h"
#include "evbus.h"
#include "fstore.h"

#define JOURNAL_DEPTH     32 /* RAM budget: at most 32 buffered alarms */
#define ALARM_REC_LEN     11
#define APPEND_ATTEMPTS   3
#define JOURNAL_STACK     1024
#define JOURNAL_PRIORITY  5

K_MSGQ_DEFINE(alarm_q, sizeof(struct ev_alarm), JOURNAL_DEPTH, 4);

static atomic_t dropped;
static struct k_thread journal_thread;
static K_THREAD_STACK_DEFINE(journal_stack, JOURNAL_STACK);

static void encode(uint8_t rec[ALARM_REC_LEN], const struct ev_alarm *a)
{
	rec[0] = FSTORE_TAG_ALARM;
	sys_put_le16(a->code, &rec[1]);
	sys_put_le32((uint32_t)a->value, &rec[3]);
	sys_put_le32(a->ts_ms, &rec[7]);
}

/* Write one alarm; the lock is held only around this record's attempts. */
static int store_record(const struct ev_alarm *a)
{
	uint8_t rec[ALARM_REC_LEN];
	int ret = -EIO;

	encode(rec, a);
	for (int attempt = 0; attempt < APPEND_ATTEMPTS; attempt++) {
		if (fstore_lock(K_MSEC(FSTORE_LOCK_WAIT_MAX_MS)) != 0) {
			ret = -EAGAIN;
			continue;
		}
		ret = fstore_append(rec, sizeof(rec));
		fstore_unlock();
		if (ret == 0) {
			return 0;
		}
	}
	return ret;
}

/* evbus handler: may run in ISR context, must not block, must copy. */
static void on_alarm(uint16_t type, const void *payload, size_t len, void *user)
{
	struct ev_alarm copy;

	ARG_UNUSED(user);
	if (type != EV_ALARM || len < sizeof(copy)) {
		return;
	}
	memcpy(&copy, payload, sizeof(copy));
	if (k_msgq_put(&alarm_q, &copy, K_NO_WAIT) != 0) {
		atomic_inc(&dropped);
	}
}

static void journal_entry(void *p1, void *p2, void *p3)
{
	struct ev_alarm a;

	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);
	for (;;) {
		k_msgq_get(&alarm_q, &a, K_FOREVER);
		if (store_record(&a) != 0) {
			atomic_inc(&dropped);
		}
	}
}

int journal_init(void)
{
	int ret = evbus_subscribe(EV_ALARM, on_alarm, NULL);

	if (ret != 0) {
		return ret;
	}
	k_thread_create(&journal_thread, journal_stack, K_THREAD_STACK_SIZEOF(journal_stack),
			journal_entry, NULL, NULL, NULL, JOURNAL_PRIORITY, 0, K_NO_WAIT);
	k_thread_name_set(&journal_thread, "journal");
	return 0;
}

uint32_t journal_dropped(void)
{
	return (uint32_t)atomic_get(&dropped);
}

int main(void)
{
	int ret = journal_init();

	if (ret != 0) {
		printk("journal_init failed: %d\n", ret);
		return ret;
	}
	printk("alarm journal running\n");
	return 0;
}
