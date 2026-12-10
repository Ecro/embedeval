/*
 * bus.h - the shared sensor I2C bus (I2C1).
 *
 * The humidity, pressure and temperature sensors and the config EEPROM all
 * sit on I2C1, and each has its own driver thread. This layer is the only
 * way to reach the bus.
 *
 * LOCKING RULES
 *   - Every transfer is made with the bus held by the calling thread:
 *     bus_acquire() ... transfers ... bus_release(). A transfer without the
 *     bus held fails with -EACCES.
 *   - Hold the bus for one transaction only (the few transfers that belong
 *     together). Never sleep, wait on another kernel object or call anything
 *     that can block while holding it: the other drivers have latency
 *     budgets. Holds longer than BUS_MAX_HOLD_US are reported as misuse.
 *   - Release it on every path, including error paths.
 *
 * CONTEXT
 *   Thread context only. Every bus_* function returns -EPERM when called
 *   from an interrupt.
 *
 * ERRORS
 *   -EIO: the device did not acknowledge (NACK). The transfer is aborted;
 *   the bus itself stays usable and must still be released as usual.
 *
 * Rule breaches are counted by bus_misuse_count() (kept on in production
 * builds; any non-zero value is a bug).
 */
#ifndef BUS_H
#define BUS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <zephyr/kernel.h>

#define BUS_MAX_HOLD_US 2000

int bus_acquire(k_timeout_t timeout); /* 0, or -EAGAIN on timeout */
void bus_release(void);

/* Plain write of len bytes to the 7-bit address addr. */
int bus_write(uint8_t addr, const uint8_t *buf, size_t len);

/* Write wlen bytes, repeated START, read rlen bytes (one transaction on the
 * wire: the usual "set register pointer, then read" access).
 */
int bus_write_read(uint8_t addr, const uint8_t *wbuf, size_t wlen, uint8_t *rbuf,
		   size_t rlen);

/* True when the calling thread holds the bus. */
bool bus_held_by_me(void);

unsigned int bus_misuse_count(void);
const char *bus_misuse_last(void);

/* I2C1 controller driver (board code): one transaction on the wire. */
int i2c1_transfer(uint8_t addr, const uint8_t *wbuf, size_t wlen, uint8_t *rbuf,
		  size_t rlen);

#endif /* BUS_H */
