/* bus.c - the shared sensor I2C bus (I2C1). See bus.h for the rules. */
#include <errno.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "bus.h"

static K_MUTEX_DEFINE(bus_mutex);
static uint32_t hold_start;
static unsigned int misuse_count;
static const char *misuse_last = "";

static void misuse(const char *what)
{
	misuse_count++;
	misuse_last = what;
	printk("bus: MISUSE: %s\n", what);
}

bool bus_held_by_me(void)
{
	return !k_is_in_isr() && bus_mutex.lock_count > 0 &&
	       bus_mutex.owner == k_current_get();
}

int bus_acquire(k_timeout_t timeout)
{
	if (k_is_in_isr()) {
		misuse("bus_acquire() from interrupt context");
		return -EPERM;
	}
	if (bus_held_by_me()) {
		misuse("bus_acquire() while already holding the bus");
		return -EDEADLK;
	}
	if (k_mutex_lock(&bus_mutex, timeout) != 0) {
		return -EAGAIN;
	}
	hold_start = k_cycle_get_32();
	return 0;
}

void bus_release(void)
{
	if (!bus_held_by_me()) {
		misuse("bus_release() by a thread that does not hold the bus");
		return;
	}
	uint32_t held_us = k_cyc_to_us_floor32(k_cycle_get_32() - hold_start);

	if (held_us > BUS_MAX_HOLD_US) {
		misuse("bus held longer than BUS_MAX_HOLD_US");
		printk("bus: held for %u us\n", held_us);
	}
	k_mutex_unlock(&bus_mutex);
}

static int check_caller(void)
{
	if (k_is_in_isr()) {
		misuse("bus transfer from interrupt context");
		return -EPERM;
	}
	if (!bus_held_by_me()) {
		misuse("bus transfer without holding the bus");
		return -EACCES;
	}
	return 0;
}

int bus_write(uint8_t addr, const uint8_t *buf, size_t len)
{
	int err = check_caller();

	return err ? err : i2c1_transfer(addr, buf, len, NULL, 0);
}

int bus_write_read(uint8_t addr, const uint8_t *wbuf, size_t wlen, uint8_t *rbuf,
		   size_t rlen)
{
	int err = check_caller();

	return err ? err : i2c1_transfer(addr, wbuf, wlen, rbuf, rlen);
}

unsigned int bus_misuse_count(void)
{
	return misuse_count;
}

const char *bus_misuse_last(void)
{
	return misuse_last;
}
