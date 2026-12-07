/*
 * ISR-safe lock-free ring buffer for Zephyr RTOS
 * Single producer (ISR) / single consumer (thread); atomic indices.
 */

#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <errno.h>

#define RING_BUF_SIZE 64 /* one slot stays free: holds 63 bytes */

struct isr_ring_buf {
	uint8_t buffer[RING_BUF_SIZE];
	atomic_t head; /* written only by the producer */
	atomic_t tail; /* written only by the consumer */
};

static struct isr_ring_buf rb;

void rb_init(void)
{
	atomic_set(&rb.head, 0);
	atomic_set(&rb.tail, 0);
}

int rb_put(uint8_t byte)
{
	uint32_t head = (uint32_t)atomic_get(&rb.head);
	uint32_t next_head = (head + 1) % RING_BUF_SIZE;

	if (next_head == (uint32_t)atomic_get(&rb.tail)) {
		return -ENOMEM; /* buffer full */
	}

	rb.buffer[head] = byte;
	/* publish the byte before moving head */
	atomic_set(&rb.head, next_head);
	return 0;
}

int rb_get(uint8_t *byte)
{
	uint32_t tail = (uint32_t)atomic_get(&rb.tail);

	if (tail == (uint32_t)atomic_get(&rb.head)) {
		return -EAGAIN; /* buffer empty */
	}

	*byte = rb.buffer[tail];
	atomic_set(&rb.tail, (tail + 1) % RING_BUF_SIZE);
	return 0;
}
