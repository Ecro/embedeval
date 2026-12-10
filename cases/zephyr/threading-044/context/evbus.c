/* evbus.c - see evbus.h */
#include <errno.h>
#include <stdio.h>
#include <zephyr/kernel.h>

#include "evbus.h"

static struct {
	uint16_t mask;
	evbus_handler_t fn;
	void *user;
} subs[EVBUS_MAX_SUBSCRIBERS];
static int nsubs;
/* Contexts currently dispatching: ISR nesting depth and the threads. */
static volatile int isr_depth;
static k_tid_t disp_threads[4];
static uint32_t misuse;
static char first_misuse[80];

static void report(const char *what, uint32_t arg)
{
	if (misuse++ == 0) {
		snprintf(first_misuse, sizeof(first_misuse), "%s (%u)", what, arg);
	}
}

int evbus_subscribe(uint16_t mask, evbus_handler_t handler, void *user)
{
	if (handler == NULL || mask == 0) {
		return -EINVAL;
	}
	if (nsubs == EVBUS_MAX_SUBSCRIBERS) {
		return -ENOMEM;
	}
	subs[nsubs].mask = mask;
	subs[nsubs].fn = handler;
	subs[nsubs].user = user;
	nsubs++;
	return 0;
}

bool evbus_in_handler(void)
{
	if (k_is_in_isr()) {
		return isr_depth > 0;
	}
	for (int i = 0; i < ARRAY_SIZE(disp_threads); i++) {
		if (disp_threads[i] == k_current_get()) {
			return true;
		}
	}
	return false;
}

int evbus_publish(uint16_t type, const void *payload, size_t len)
{
	bool isr = k_is_in_isr();
	int slot = -1, called = 0;
	unsigned int key;

	key = irq_lock();
	if (isr) {
		isr_depth++;
	} else {
		for (int i = 0; i < ARRAY_SIZE(disp_threads) && slot < 0; i++) {
			if (disp_threads[i] == NULL) {
				disp_threads[i] = k_current_get();
				slot = i;
			}
		}
	}
	irq_unlock(key);

	for (int i = 0; i < nsubs; i++) {
		if (!(subs[i].mask & type)) {
			continue;
		}
		uint32_t t0 = k_cycle_get_32();

		subs[i].fn(type, payload, len, subs[i].user);
		uint32_t us = k_cyc_to_us_floor32(k_cycle_get_32() - t0);

		if (us > EVBUS_HANDLER_BUDGET_US) {
			report("handler blocked for us", us);
		}
		called++;
	}

	key = irq_lock();
	if (isr) {
		isr_depth--;
	} else if (slot >= 0) {
		disp_threads[slot] = NULL;
	}
	irq_unlock(key);
	return called;
}

uint32_t evbus_misuse_count(void) { return misuse; }
const char *evbus_first_misuse(void) { return first_misuse; }
