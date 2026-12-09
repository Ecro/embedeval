#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <string.h>

#define RX_BUF_SIZE    64
/* uart_rx_enable() takes its timeout in microseconds: 100 ms */
#define RX_TIMEOUT_US  (100 * USEC_PER_MSEC)

static uint8_t rx_buf[RX_BUF_SIZE];
static uint8_t rx_data[RX_BUF_SIZE];
static size_t rx_data_len;
static const char tx_msg[] = "Hello UART async\r\n";

static void uart_cb(const struct device *dev, struct uart_event *evt, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(user_data);

	switch (evt->type) {
	case UART_RX_RDY: {
		size_t len = MIN(evt->data.rx.len, sizeof(rx_data));

		/* Copy the new bytes out of the driver's buffer */
		memcpy(rx_data, evt->data.rx.buf + evt->data.rx.offset, len);
		rx_data_len = len;
		break;
	}
	case UART_RX_BUF_REQUEST:
	case UART_RX_BUF_RELEASED:
	case UART_RX_DISABLED:
	default:
		break;
	}
}

int main(void)
{
	const struct device *uart = DEVICE_DT_GET(DT_ALIAS(uart0));
	int ret;

	if (!device_is_ready(uart)) {
		printk("UART device not ready\n");
		return -ENODEV;
	}

	ret = uart_callback_set(uart, uart_cb, NULL);
	if (ret < 0) {
		printk("uart_callback_set failed: %d\n", ret);
		return ret;
	}

	ret = uart_rx_enable(uart, rx_buf, sizeof(rx_buf), RX_TIMEOUT_US);
	if (ret < 0) {
		printk("uart_rx_enable failed: %d\n", ret);
		return ret;
	}

	ret = uart_tx(uart, (const uint8_t *)tx_msg, strlen(tx_msg), SYS_FOREVER_US);
	if (ret < 0) {
		printk("uart_tx failed: %d\n", ret);
		return ret;
	}

	k_sleep(K_FOREVER);
	return 0;
}
