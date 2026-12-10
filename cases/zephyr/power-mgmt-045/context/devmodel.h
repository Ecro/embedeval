/*
 * devmodel.h - project device model and runtime power management.
 *
 * Every driver is a struct pdev registered with dm_register() before
 * dm_init_all() runs. Thread context only: nothing here may be called
 * from an ISR.
 *
 * Init order: dm_init_all() calls a device's init() only after every
 * device named in its deps[] has initialised successfully; independent
 * devices go in registration order. If a dep is missing or failed, the
 * device is marked failed and dm_get() returns NULL for it.
 *
 * Runtime PM: every device starts SUSPENDED with a usage count of 0, and
 * that includes the moment its init() runs (its deps are initialised but
 * suspended). Hardware may only be touched while its device's count is
 * above zero.
 *   pm_get(dev): count 0 -> 1: pm_get() each dep in deps[] order, then
 *                dev->pm_resume(). Returns 0, or a negative errno with
 *                NOTHING taken (deps released again): a failed pm_get()
 *                must not be balanced with pm_put().
 *   pm_put(dev): count 1 -> 0: dev->pm_suspend() (deps still active),
 *                then pm_put() each dep in reverse order.
 * Every successful pm_get() is balanced by exactly one pm_put(), on every
 * path including errors. A driver that needs its hardware in init() takes
 * pm_get() on itself (allowed while its init() runs) or on its deps and
 * releases it before returning: init() must leave all usage counts as it
 * found them. Drivers do not hold a count while idle: a device nobody is
 * using must end up suspended.
 * pm_resume()/pm_suspend() run with the deps active and the PM lock held;
 * they may use their deps' operations (bus transfers) but must not call
 * pm_get()/pm_put().
 *
 * Violations (unbalanced put or init, using a suspended or uninitialised
 * device) are counted; the first is kept for the debug shell.
 */
#ifndef DEVMODEL_H
#define DEVMODEL_H

#include <stdint.h>

#define DM_MAX_DEPS 4

struct pdev {
	const char *name;
	const char *const *deps;              /* NULL-terminated names, or NULL */
	int (*init)(struct pdev *dev);        /* required; 0 or -errno */
	int (*pm_resume)(struct pdev *dev);   /* optional; 0 or -errno */
	int (*pm_suspend)(struct pdev *dev);  /* optional */
	void *data;                           /* driver private */
	/* private to devmodel.c */
	uint8_t state, ndeps;
	int pm_count;
	struct pdev *dep[DM_MAX_DEPS];
	struct pdev *next;
};

/* 0, -EALREADY (name taken), -EBUSY (after dm_init_all), -EINVAL. */
int dm_register(struct pdev *dev);
/* 0 when every registered device is ready, else -ENODEV. Call once. */
int dm_init_all(void);
/* The named device if it initialised successfully, else NULL. */
struct pdev *dm_get(const char *name);

int pm_get(struct pdev *dev);
int pm_put(struct pdev *dev);
int dm_pm_count(const struct pdev *dev); /* diagnostics */

void dm_misuse(const char *what);
int dm_misuse_count(void);
const char *dm_misuse_first(void);

#endif /* DEVMODEL_H */
