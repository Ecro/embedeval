/*
 * link.c - frame link layer. See link.h for the ownership rules.
 */
#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "link.h"

K_MSGQ_DEFINE(txq0, sizeof(struct netbuf *), LINK_TXQ_DEPTH, sizeof(void *));
K_MSGQ_DEFINE(txq1, sizeof(struct netbuf *), LINK_TXQ_DEPTH, sizeof(void *));

static struct k_msgq *const txq[LINK_PORTS] = {&txq0, &txq1};

static struct {
	link_rx_cb_t cb;
	void *user;
	bool up;
	unsigned int rx_dropped;
} ports[LINK_PORTS] = {{.up = true}, {.up = true}};

static unsigned int misuse_count;

static void misuse(const char *what)
{
	misuse_count++;
	printk("link: MISUSE: %s\n", what);
}

int link_set_rx_cb(int port, link_rx_cb_t cb, void *user)
{
	if (port < 0 || port >= LINK_PORTS) {
		return -EINVAL;
	}
	unsigned int key = irq_lock();

	ports[port].cb = cb;
	ports[port].user = user;
	irq_unlock(key);
	return 0;
}

int link_send(int port, struct netbuf *nb)
{
	if (k_is_in_isr()) {
		misuse("link_send() from interrupt context");
		return -EPERM;
	}
	if (port < 0 || port >= LINK_PORTS) {
		return -EINVAL;
	}
	if (!nb_is_live(nb)) {
		misuse("link_send() of a buffer the caller does not hold");
		return -EINVAL;
	}
	if (nb->len == 0 || nb->len > NB_DATA_SIZE) {
		return -EINVAL;
	}
	if (!ports[port].up) {
		return -ENETDOWN;
	}
	if (k_msgq_put(txq[port], &nb, K_NO_WAIT) != 0) {
		return -EAGAIN;
	}
	return 0;
}

bool link_is_up(int port)
{
	return port >= 0 && port < LINK_PORTS && ports[port].up;
}

unsigned int link_rx_dropped(int port)
{
	return (port >= 0 && port < LINK_PORTS) ? ports[port].rx_dropped : 0;
}

unsigned int link_misuse_count(void)
{
	return misuse_count;
}

void link_phy_rx_isr(int port, const uint8_t *frame, size_t len)
{
	if (port < 0 || port >= LINK_PORTS || len > NB_DATA_SIZE) {
		return;
	}
	struct netbuf *nb = nb_alloc(K_NO_WAIT);

	if (nb == NULL) {
		ports[port].rx_dropped++;
		return;
	}
	memcpy(nb->data, frame, len);
	nb->len = (uint16_t)len;
	if (ports[port].cb != NULL) {
		ports[port].cb(port, nb, ports[port].user);
	}
	nb_unref(nb); /* the link layer's own reference */
}

void link_phy_carrier(int port, bool up)
{
	if (port >= 0 && port < LINK_PORTS) {
		ports[port].up = up;
	}
}

static void tx_thread(void *p1, void *p2, void *p3)
{
	int port = (int)(intptr_t)p1;
	struct netbuf *nb;

	ARG_UNUSED(p2);
	ARG_UNUSED(p3);
	for (;;) {
		k_msgq_get(txq[port], &nb, K_FOREVER);
		(void)phy_tx(port, nb->data, nb->len);
		nb_unref(nb);
	}
}

K_THREAD_DEFINE(link_tx0, 1024, tx_thread, (void *)0, NULL, NULL, 4, 0, 0);
K_THREAD_DEFINE(link_tx1, 1024, tx_thread, (void *)1, NULL, NULL, 4, 0, 0);
