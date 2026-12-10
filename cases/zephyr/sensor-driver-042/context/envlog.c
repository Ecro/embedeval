/* envlog.c - the environmental data log. See envlog.h. */
#include <errno.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "bus.h"
#include "envlog.h"

#define ENVLOG_CAPACITY 256
#define FLASH_WRITE_MS  3

static struct env_sample log_buf[ENVLOG_CAPACITY];
static unsigned int log_count;
static unsigned int misuse_count;
static K_MUTEX_DEFINE(log_mutex);

int envlog_put(const struct env_sample *s)
{
	if (k_is_in_isr()) {
		misuse_count++;
		printk("envlog: MISUSE: envlog_put() from interrupt context\n");
	} else if (bus_held_by_me()) {
		misuse_count++;
		printk("envlog: MISUSE: envlog_put() while holding the I2C1 bus\n");
	}

	unsigned int key = irq_lock();
	int ret = -ENOSPC;

	if (log_count < ENVLOG_CAPACITY) {
		log_buf[log_count++] = *s;
		ret = 0;
	}
	irq_unlock(key);

	if (!k_is_in_isr()) {
		/* flash program + verify */
		k_mutex_lock(&log_mutex, K_FOREVER);
		k_sleep(K_MSEC(FLASH_WRITE_MS));
		k_mutex_unlock(&log_mutex);
	}
	return ret;
}

unsigned int envlog_count(void)
{
	return log_count;
}

int envlog_get(unsigned int idx, struct env_sample *out)
{
	if (idx >= log_count) {
		return -ENOENT;
	}
	*out = log_buf[idx];
	return 0;
}

void envlog_clear(void)
{
	unsigned int key = irq_lock();

	log_count = 0;
	irq_unlock(key);
}

unsigned int envlog_misuse_count(void)
{
	return misuse_count;
}
