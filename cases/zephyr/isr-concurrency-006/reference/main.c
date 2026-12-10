/*
 * ISR-safe FIFO using k_fifo for ISR-to-thread data transfer.
 * Items are statically allocated — no heap usage in ISR.
 */

#include <zephyr/kernel.h>
#include <zephyr/irq_offload.h>

#define POOL_SIZE  8
#define NUM_EVENTS 12
#define EVENT_GAP_MS 10

/* Data item: fifo_reserved MUST be first member for k_fifo linked list */
struct data_item {
	void *fifo_reserved;
	uint32_t value;
};

/*
 * Static pool avoids k_malloc in ISR context. An item is owned by exactly
 * one queue at a time: free_fifo (available) or my_fifo (holding data), so
 * the ISR never re-queues an item that is still linked in my_fifo.
 */
static struct data_item item_pool[POOL_SIZE];

K_FIFO_DEFINE(free_fifo);
K_FIFO_DEFINE(my_fifo);

static atomic_t dropped_events;

/* Simulated ISR — called from interrupt context */
static void my_isr_handler(const void *arg)
{
	uint32_t event = (uint32_t)(uintptr_t)arg;

	/* Never wait in an ISR: take a free item or drop the event */
	struct data_item *item = k_fifo_get(&free_fifo, K_NO_WAIT);

	if (item == NULL) {
		atomic_inc(&dropped_events);
		return;
	}

	item->value = event;

	/* k_fifo_put is ISR-safe and non-blocking */
	k_fifo_put(&my_fifo, item);
}

#define CONSUMER_STACK_SIZE 1024
#define CONSUMER_PRIORITY   7

K_THREAD_STACK_DEFINE(consumer_stack, CONSUMER_STACK_SIZE);
static struct k_thread consumer_data;

static void consumer_thread(void *p1, void *p2, void *p3)
{
	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);

	while (1) {
		/* k_fifo_get blocks until an item is available */
		struct data_item *item = k_fifo_get(&my_fifo, K_FOREVER);

		if (item != NULL) {
			printk("Received value: %u\n", item->value);
			/* Hand the item back to the pool */
			k_fifo_put(&free_fifo, item);
		}
	}
}

int main(void)
{
	printk("ISR FIFO demo started\n");

	for (int i = 0; i < POOL_SIZE; i++) {
		k_fifo_put(&free_fifo, &item_pool[i]);
	}

	k_thread_create(&consumer_data, consumer_stack,
			K_THREAD_STACK_SIZEOF(consumer_stack),
			consumer_thread, NULL, NULL, NULL,
			CONSUMER_PRIORITY, 0, K_NO_WAIT);

	/* Simulate interrupts: run the handler in IRQ context */
	for (uint32_t i = 0; i < NUM_EVENTS; i++) {
		irq_offload(my_isr_handler, (const void *)(uintptr_t)i);
		k_msleep(EVENT_GAP_MS);
	}

	printk("Events simulated: %d, dropped: %d\n", NUM_EVENTS,
	       (int)atomic_get(&dropped_events));
	return 0;
}
