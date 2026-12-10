/*
 * Frame relay between port 0 and port 1.
 *
 * RX callbacks run in the PHY interrupt and only lend us the buffer, so the
 * callback takes its own reference and queues the buffer for the relay
 * thread; link_send() is thread-context only. The relay thread owns that
 * reference until link_send() accepts it (ownership moves to the link layer)
 * or the frame is dropped (we drop the reference ourselves).
 */
#include <errno.h>
#include <stdint.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/printk.h>

#include "link.h"
#include "netbuf.h"

#define RELAY_QUEUE_DEPTH 6 /* a burst of 6 frames must not be lost */
#define RELAY_STACK_SIZE  1024
#define RELAY_PRIORITY    5

struct relay_item {
	struct netbuf *nb;
	int in_port;
};

K_MSGQ_DEFINE(relay_q, sizeof(struct relay_item), RELAY_QUEUE_DEPTH, sizeof(void *));
K_THREAD_STACK_DEFINE(relay_stack, RELAY_STACK_SIZE);
static struct k_thread relay_thread_data;

static atomic_t stat_forwarded;
static atomic_t stat_dropped;

/* Interrupt context: keep a reference and hand the frame to the thread. */
static void relay_rx_cb(int port, struct netbuf *nb, void *user)
{
	struct relay_item item = {.nb = nb, .in_port = port};

	ARG_UNUSED(user);
	nb_ref(nb);
	if (k_msgq_put(&relay_q, &item, K_NO_WAIT) != 0) {
		nb_unref(nb);
		atomic_inc(&stat_dropped);
	}
}

static void relay_drop(struct netbuf *nb)
{
	nb_unref(nb);
	atomic_inc(&stat_dropped);
}

static void relay_forward(struct netbuf *nb, int out_port)
{
	if (nb->len == 0 || nb->data[0] <= 1) {
		relay_drop(nb);
		return;
	}
	nb->data[0]--;

	for (;;) {
		int err = link_send(out_port, nb);

		if (err == 0) {
			/* the link layer owns our reference now */
			atomic_inc(&stat_forwarded);
			return;
		}
		if (err != -EAGAIN) {
			/* -ENETDOWN (or a bad frame): still ours to drop */
			relay_drop(nb);
			return;
		}
		k_msleep(1);
	}
}

static void relay_thread(void *p1, void *p2, void *p3)
{
	struct relay_item item;

	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);

	for (;;) {
		k_msgq_get(&relay_q, &item, K_FOREVER);
		relay_forward(item.nb, item.in_port == 0 ? 1 : 0);
	}
}

int relay_init(void)
{
	k_thread_create(&relay_thread_data, relay_stack, K_THREAD_STACK_SIZEOF(relay_stack),
			relay_thread, NULL, NULL, NULL, RELAY_PRIORITY, 0, K_NO_WAIT);
	k_thread_name_set(&relay_thread_data, "relay");

	for (int port = 0; port < LINK_PORTS; port++) {
		int err = link_set_rx_cb(port, relay_rx_cb, NULL);

		if (err != 0) {
			return err;
		}
	}
	return 0;
}

void relay_get_stats(uint32_t *forwarded, uint32_t *dropped)
{
	*forwarded = (uint32_t)atomic_get(&stat_forwarded);
	*dropped = (uint32_t)atomic_get(&stat_dropped);
}

int main(void)
{
	int err = relay_init();

	if (err != 0) {
		printk("relay_init failed: %d\n", err);
		return err;
	}
	printk("relay running\n");
	return 0;
}
