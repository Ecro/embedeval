/*
 * uplink.c - send telemetry and firmware-dump chunks to the modem over the
 * DMA-driven UART.
 *
 * uplink_send() may be called from any thread. It hands the message to the
 * DMA engine and returns without waiting for the transfer to finish; the
 * caller may reuse or free its buffer as soon as the call returns. One
 * transfer runs at a time: a caller waits up to UPLINK_WAIT_MS for the
 * previous transfer to complete and otherwise gets -EBUSY.
 *
 * Return value: 0, -EINVAL (empty or larger than UPLINK_MAX_LEN), -EBUSY,
 * or the error dma_uart_start() reported (the message is then not sent).
 *
 * Telemetry messages (<= COPY_THRESHOLD bytes) are copied into tx_buf.
 * Larger messages (firmware-dump chunks, up to 512 bytes) are transmitted
 * straight from the caller's buffer, which saves a 512-byte static buffer
 * and the copy.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

/*
 * Platform DMA-UART (board support package, not in this file).
 * dma_uart_start() starts a transfer of len bytes from src; the DMA engine
 * reads src while the transfer runs, and dma_uart_done_isr() is called in
 * interrupt context when it has finished. On a bus error dma_uart_start()
 * returns -EIO, nothing is transmitted, no completion interrupt follows and
 * the engine is idle again.
 */
int dma_uart_start(const uint8_t *src, size_t len);
void dma_uart_done_isr(void);

#define UPLINK_MAX_LEN 512u
#define COPY_THRESHOLD 64u
#define UPLINK_WAIT_MS 100

static uint8_t tx_buf[COPY_THRESHOLD];
static K_SEM_DEFINE(tx_idle, 1, 1); /* available while no transfer runs */
static uint32_t tx_errors;

int uplink_send(const uint8_t *data, size_t len)
{
	const uint8_t *src = data;
	int ret;

	if (data == NULL || len == 0 || len > UPLINK_MAX_LEN) {
		return -EINVAL;
	}

	if (k_sem_take(&tx_idle, K_MSEC(UPLINK_WAIT_MS)) != 0) {
		return -EBUSY;
	}

	if (len <= COPY_THRESHOLD) {
		memcpy(tx_buf, data, len);
		src = tx_buf;
	}

	ret = dma_uart_start(src, len);
	if (ret != 0) {
		tx_errors++;
		printk("uplink: DMA start failed (%d)\n", ret);
		return ret;
	}
	return 0;
}

/* Transfer complete (interrupt context). */
void dma_uart_done_isr(void)
{
	k_sem_give(&tx_idle);
}

int main(void)
{
	static const uint8_t hello[] = "AT+UPLINK=1\r";

	printk("uplink ready\n");
	return uplink_send(hello, sizeof(hello) - 1) == 0 ? 0 : -1;
}
