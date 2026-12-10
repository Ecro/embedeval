/* netbuf.c - fixed pool of reference-counted frame buffers. See netbuf.h. */
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "netbuf.h"

static struct netbuf pool[NB_COUNT];
static struct k_spinlock pool_lock;
static K_SEM_DEFINE(pool_free, NB_COUNT, NB_COUNT);
static unsigned int misuse_count;
static const char *misuse_last = "";

static void misuse(const char *what)
{
	misuse_count++;
	misuse_last = what;
	printk("netbuf: MISUSE: %s\n", what);
}

bool nb_is_live(const struct netbuf *nb)
{
	return nb >= &pool[0] && nb < &pool[NB_COUNT] && nb->refs > 0;
}

struct netbuf *nb_alloc(k_timeout_t timeout)
{
	struct netbuf *nb = NULL;

	if (k_is_in_isr() && !K_TIMEOUT_EQ(timeout, K_NO_WAIT)) {
		misuse("nb_alloc() with a timeout from interrupt context");
		timeout = K_NO_WAIT;
	}
	if (k_sem_take(&pool_free, timeout) != 0) {
		return NULL;
	}
	K_SPINLOCK(&pool_lock) {
		for (int i = 0; i < NB_COUNT && nb == NULL; i++) {
			if (pool[i].refs == 0) {
				nb = &pool[i];
				nb->refs = 1;
				nb->len = 0;
			}
		}
	}
	return nb;
}

void nb_ref(struct netbuf *nb)
{
	k_spinlock_key_t key = k_spin_lock(&pool_lock);

	if (!nb_is_live(nb)) {
		k_spin_unlock(&pool_lock, key);
		misuse("nb_ref() on a buffer that is free (or not a netbuf)");
		return;
	}
	nb->refs++;
	k_spin_unlock(&pool_lock, key);
}

void nb_unref(struct netbuf *nb)
{
	k_spinlock_key_t key = k_spin_lock(&pool_lock);

	if (!nb_is_live(nb)) {
		k_spin_unlock(&pool_lock, key);
		misuse("nb_unref() on a buffer that is free (or not a netbuf)");
		return;
	}
	bool last = (--nb->refs == 0);

	if (last) {
		/* poison: a stale pointer now reads garbage, not the old frame */
		memset(nb->data, 0xDB, sizeof(nb->data));
		nb->len = 0xDBDB;
	}
	k_spin_unlock(&pool_lock, key);
	if (last) {
		k_sem_give(&pool_free);
	}
}

unsigned int nb_free_count(void)
{
	return k_sem_count_get(&pool_free);
}

unsigned int nb_misuse_count(void)
{
	return misuse_count;
}

const char *nb_misuse_last(void)
{
	return misuse_last;
}
