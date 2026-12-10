/* fstore.h - append-only record log in external flash.
 *
 * Several modules write to the same log (diagnostics, alarm journal, ...).
 *
 * Locking convention: every append is made with the store lock held by the
 * calling thread:
 *
 *	if (fstore_lock(K_MSEC(FSTORE_LOCK_WAIT_MAX_MS)) == 0) {
 *		ret = fstore_append(rec, len);
 *		fstore_unlock();
 *	}
 *
 * Hold the lock only around the append of one record (and that record's
 * retries), never while waiting for anything else: other writers wait at
 * most FSTORE_LOCK_WAIT_MAX_MS for it and lose their record on a timeout.
 * Release it on every path, error paths included.
 *
 * fstore_lock() and fstore_append() block: one flash program operation takes
 * about 4 ms. Thread context only: never call them from an ISR or from an
 * evbus handler (evbus.h). Such calls are refused and logged as misuse.
 *
 * Record format: byte 0 is the writer's tag (FSTORE_TAG_*); the writer
 * defines the rest. Multi-byte fields are stored little-endian.
 */
#ifndef FSTORE_H_
#define FSTORE_H_

#include <stddef.h>
#include <stdint.h>
#include <zephyr/kernel.h>

#define FSTORE_REC_MAX          32
#define FSTORE_LOCK_WAIT_MAX_MS 50

#define FSTORE_TAG_DIAG  0x10
#define FSTORE_TAG_ALARM 0xA1

/* 0 when locked; -EAGAIN on timeout; -EPERM from an ISR or evbus handler. */
int fstore_lock(k_timeout_t timeout);
void fstore_unlock(void);

/* Append one record of 1..FSTORE_REC_MAX bytes. Caller holds the lock.
 *   0        the record is in flash
 *   -EIO     the program operation failed; nothing was stored and the same
 *            record may be appended again
 *   -ENOSPC  the log is full
 *   -EINVAL  bad length
 *   -EACCES  the caller does not hold the store lock
 *   -EPERM   called from an ISR or an evbus handler
 */
int fstore_append(const void *rec, size_t len);

/* Service and diagnostics shell. */
int fstore_count(void);
int fstore_read(int index, void *buf, size_t cap); /* record length or -errno */
int fstore_format(void);                           /* caller holds the lock */
uint32_t fstore_misuse_count(void);
const char *fstore_first_misuse(void);

#endif /* FSTORE_H_ */
