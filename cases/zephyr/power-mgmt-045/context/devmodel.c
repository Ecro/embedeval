/* devmodel.c - see devmodel.h for the rules drivers follow. */
#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include "devmodel.h"

enum { DM_REGISTERED, DM_INITIALIZING, DM_READY, DM_FAILED };

static struct pdev *dm_list;
static bool dm_started;
static K_MUTEX_DEFINE(pm_lock);
static int misuse_count;
static const char *misuse_first = "none";

void dm_misuse(const char *what)
{
	if (misuse_count++ == 0) {
		misuse_first = what;
	}
	printk("devmodel: MISUSE: %s\n", what);
}
int dm_misuse_count(void) { return misuse_count; }
const char *dm_misuse_first(void) { return misuse_first; }
int dm_pm_count(const struct pdev *dev) { return dev->pm_count; }

static struct pdev *find(const char *name)
{
	struct pdev *d = dm_list;

	while (d && strcmp(d->name, name) != 0) {
		d = d->next;
	}
	return d;
}

int dm_register(struct pdev *dev)
{
	struct pdev **tail = &dm_list;

	if (!dev || !dev->name || !dev->init) {
		return -EINVAL;
	}
	if (dm_started || find(dev->name)) {
		return dm_started ? -EBUSY : -EALREADY;
	}
	while (*tail) {
		tail = &(*tail)->next;
	}
	dev->state = DM_REGISTERED;
	dev->ndeps = dev->pm_count = 0;
	dev->next = NULL;
	*tail = dev;
	return 0;
}

/* 1 = all deps ready, 0 = not yet, -1 = a dep is missing or failed. */
static int deps_status(struct pdev *d)
{
	d->ndeps = 0;
	for (int i = 0; d->deps && d->deps[i]; i++) {
		struct pdev *p = find(d->deps[i]);

		if (!p || p->state == DM_FAILED || i >= DM_MAX_DEPS) {
			return -1;
		}
		if (p->state != DM_READY) {
			return 0;
		}
		d->dep[d->ndeps++] = p;
	}
	return 1;
}

int dm_init_all(void)
{
	int ret = 0, st, counts[DM_MAX_DEPS];
	bool progress = true;

	dm_started = true;
	while (progress) {
		progress = false;
		for (struct pdev *d = dm_list; d; d = d->next) {
			if (d->state != DM_REGISTERED || (st = deps_status(d)) == 0) {
				continue;
			}
			progress = true;
			if (st < 0) {
				d->state = DM_FAILED;
				continue;
			}
			for (int i = 0; i < d->ndeps; i++) {
				counts[i] = d->dep[i]->pm_count;
			}
			d->state = DM_INITIALIZING;
			d->state = d->init(d) ? DM_FAILED : DM_READY;
			bool balanced = d->pm_count == 0;

			for (int i = 0; i < d->ndeps; i++) {
				balanced &= d->dep[i]->pm_count == counts[i];
			}
			if (!balanced) {
				dm_misuse("init() left PM usage counts changed");
			}
		}
	}
	for (struct pdev *d = dm_list; d; d = d->next) {
		ret = d->state == DM_READY ? ret : -ENODEV;
	}
	return ret;
}

struct pdev *dm_get(const char *name)
{
	struct pdev *d = find(name);

	return (d && d->state == DM_READY) ? d : NULL;
}

int pm_get(struct pdev *dev)
{
	int i = 0, err = 0;

	if (k_is_in_isr() || (dev->state != DM_READY && dev->state != DM_INITIALIZING)) {
		dm_misuse("pm_get() from ISR or on a device that is not initialised");
		return -ENODEV;
	}
	k_mutex_lock(&pm_lock, K_FOREVER);
	if (dev->pm_count == 0) {
		for (i = 0; i < dev->ndeps && !err; i++) {
			err = pm_get(dev->dep[i]);
		}
		if (!err && dev->pm_resume) {
			err = dev->pm_resume(dev);
			i++;
		}
		while (err && --i > 0) { /* release the deps taken */
			pm_put(dev->dep[i - 1]);
		}
	}
	dev->pm_count += err ? 0 : 1;
	k_mutex_unlock(&pm_lock);
	return err;
}

int pm_put(struct pdev *dev)
{
	if (k_is_in_isr()) {
		dm_misuse("pm_put() from ISR");
		return -EPERM;
	}
	k_mutex_lock(&pm_lock, K_FOREVER);
	if (dev->pm_count == 0) {
		dm_misuse("unbalanced pm_put()");
	} else if (--dev->pm_count == 0) {
		if (dev->pm_suspend) {
			(void)dev->pm_suspend(dev);
		}
		for (int i = dev->ndeps; i > 0; i--) {
			pm_put(dev->dep[i - 1]);
		}
	}
	k_mutex_unlock(&pm_lock);
	return 0;
}
