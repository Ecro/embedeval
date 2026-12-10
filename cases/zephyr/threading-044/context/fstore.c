/* fstore.c - see fstore.h */
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/kernel.h>

#include "evbus.h"
#include "fstore.h"

/* Board flash driver (provided by the board support code). Programs len
 * bytes at offset of the log partition; about 4 ms; 0 or -EIO.
 */
int flash_hw_program(uint32_t offset, const void *data, size_t len);

#define LOG_SIZE    8192
#define MAX_RECORDS 512

static K_MUTEX_DEFINE(store_lock);
static uint8_t log_area[LOG_SIZE]; /* RAM mirror of the partition */
static uint16_t rec_off[MAX_RECORDS];
static uint8_t rec_len[MAX_RECORDS];
static int rec_count;
static size_t used;
static uint32_t misuse;
static char first_misuse[80];

static void report(const char *what)
{
	if (misuse++ == 0) {
		snprintf(first_misuse, sizeof(first_misuse), "%s", what);
	}
}

/* Blocking calls are refused from an ISR or an evbus handler. */
static bool wrong_context(const char *fn)
{
	bool bad = k_is_in_isr() || evbus_in_handler();

	if (bad) {
		report(fn);
	}
	return bad;
}

int fstore_lock(k_timeout_t timeout)
{
	if (wrong_context("fstore_lock from ISR/evbus handler")) {
		return -EPERM;
	}
	return k_mutex_lock(&store_lock, timeout) == 0 ? 0 : -EAGAIN;
}

void fstore_unlock(void)
{
	if (store_lock.owner != k_current_get()) {
		report("fstore_unlock by a thread not holding the lock");
		return;
	}
	k_mutex_unlock(&store_lock);
}

int fstore_append(const void *rec, size_t len)
{
	int ret;

	if (wrong_context("fstore_append from ISR/evbus handler")) {
		return -EPERM;
	}
	if (store_lock.owner != k_current_get()) {
		report("fstore_append without holding the store lock");
		return -EACCES;
	}
	if (rec == NULL || len == 0 || len > FSTORE_REC_MAX) {
		return -EINVAL;
	}
	if (rec_count == MAX_RECORDS || used + len > LOG_SIZE) {
		return -ENOSPC;
	}
	ret = flash_hw_program(used, rec, len);
	if (ret != 0) {
		return ret;
	}
	memcpy(&log_area[used], rec, len);
	rec_off[rec_count] = used;
	rec_len[rec_count] = len;
	rec_count++;
	used += len;
	return 0;
}

int fstore_count(void) { return rec_count; }

int fstore_read(int index, void *buf, size_t cap)
{
	if (index < 0 || index >= rec_count || cap < rec_len[index]) {
		return -EINVAL;
	}
	memcpy(buf, &log_area[rec_off[index]], rec_len[index]);
	return rec_len[index];
}

int fstore_format(void)
{
	if (store_lock.owner != k_current_get()) {
		report("fstore_format without holding the store lock");
		return -EACCES;
	}
	rec_count = 0;
	used = 0;
	return 0;
}

uint32_t fstore_misuse_count(void) { return misuse; }
const char *fstore_first_misuse(void) { return first_misuse; }
