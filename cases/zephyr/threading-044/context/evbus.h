/* evbus.h - in-process publish/subscribe event bus.
 *
 * Dispatch is synchronous: evbus_publish() calls every matching handler
 * directly, in the publisher's context, before it returns. Publishers include
 * interrupt handlers, so a handler may run in ISR context or in any thread.
 *
 * Rules for handlers (every subscriber in the project follows them):
 *  - Never block: no sleeping, no busy waits, no waiting on a semaphore,
 *    mutex, queue or other kernel object with any timeout except K_NO_WAIT,
 *    no flash or bus access (fstore.h, i2c, ...). Hand longer work to a
 *    thread or a work item. The bus times every handler call and logs a
 *    misuse when one takes longer than EVBUS_HANDLER_BUDGET_US.
 *  - The payload pointer is valid only for the duration of the call: the
 *    publisher reuses its buffer as soon as evbus_publish() returns. Copy
 *    what you need; never keep the pointer.
 */
#ifndef EVBUS_H_
#define EVBUS_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define EVBUS_MAX_SUBSCRIBERS   8
#define EVBUS_HANDLER_BUDGET_US 100

typedef void (*evbus_handler_t)(uint16_t type, const void *payload, size_t len,
				void *user);

/* Call handler for every event whose type is in mask. Thread context, at
 * init time only. Returns 0, -EINVAL (no handler or empty mask) or -ENOMEM.
 */
int evbus_subscribe(uint16_t mask, evbus_handler_t handler, void *user);

/* Dispatch one event (type is a single EV_* bit, len the size of its
 * payload struct) to every matching handler. Callable from ISRs and threads.
 * Returns the number of handlers called, or a negative errno.
 */
int evbus_publish(uint16_t type, const void *payload, size_t len);

/* True while the caller is executing inside an evbus handler. Modules that
 * must not be entered from a handler (fstore) check it.
 */
bool evbus_in_handler(void);

/* Diagnostics: rule violations seen so far, and a description of the first. */
uint32_t evbus_misuse_count(void);
const char *evbus_first_misuse(void);

#endif /* EVBUS_H_ */
