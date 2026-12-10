/*
 * uart_tx.c - interrupt-driven, non-blocking UART transmit path.
 *
 * Producer threads (protocol, logger) call uart_tx_write(), which copies a
 * whole frame into the TX ring or rejects it with -EAGAIN when it does not
 * fit: frames are never split, truncated or interleaved. The TX-empty
 * interrupt calls uart_tx_isr(), which moves one byte from the ring to the
 * transmit data register per call and switches itself off once the ring is
 * empty. The host can stall the link with hardware flow control (CTS) for
 * seconds; the ring then fills up and producers retry later.
 *
 * Concurrency: producers serialise on tx_lock and are the only writers of
 * `head`; the ISR is the only writer of `tail`. Bytes are copied into the
 * ring before `head` is advanced, so the ISR never sees an unfilled slot.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/sys/util.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* Platform UART (board support package, not in this file). */
void uart_hw_put(uint8_t byte);           /* write the transmit data register */
void uart_hw_tx_irq_enable(bool enable);  /* TX-empty interrupt on/off */

#define TX_RING_SIZE 1024u
/*
 * One slot always stays empty: head == tail means "empty", so a ring that
 * accepted TX_RING_SIZE bytes would look empty and its contents be lost.
 */
#define TX_RING_CAPACITY (TX_RING_SIZE - 1u)

static uint8_t ring[TX_RING_SIZE];
static volatile uint32_t head; /* next slot to fill (producers) */
static volatile uint32_t tail; /* next byte to send (ISR) */
static K_MUTEX_DEFINE(tx_lock);

static uint32_t ring_used(void)
{
	return (head + TX_RING_SIZE - tail) % TX_RING_SIZE;
}

/*
 * Queue one frame for transmission. Returns 0, -EINVAL for an empty or
 * oversized frame, or -EAGAIN if the ring has no room for the whole frame.
 */
int uart_tx_write(const uint8_t *data, size_t len)
{
	if (data == NULL || len == 0 || len > TX_RING_CAPACITY) {
		return -EINVAL;
	}

	k_mutex_lock(&tx_lock, K_FOREVER);

	if (len > TX_RING_CAPACITY - ring_used()) {
		k_mutex_unlock(&tx_lock);
		return -EAGAIN;
	}

	uint32_t h = head;

	if (h + len < TX_RING_SIZE) {
		memcpy(&ring[h], data, len);
	} else {
		size_t first = TX_RING_SIZE - h;

		memcpy(&ring[h], data, first);
		memcpy(&ring[0], data + first, len - first);
	}

	h += len;
	if (h >= TX_RING_SIZE) {
		h -= TX_RING_SIZE; /* a frame ending exactly at the end wraps to 0 */
	}
	head = h;

	k_mutex_unlock(&tx_lock);

	uart_hw_tx_irq_enable(true);
	return 0;
}

/* TX-empty interrupt: the transmitter can take one more byte. */
void uart_tx_isr(void)
{
	if (tail == head) {
		uart_hw_tx_irq_enable(false);
		return;
	}
	uart_hw_put(ring[tail]);
	tail = (tail + 1) % TX_RING_SIZE;
}

int main(void)
{
	static const uint8_t banner[] = "uart tx ready\r\n";

	(void)uart_tx_write(banner, sizeof(banner) - 1);
	return 0;
}
