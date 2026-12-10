/*
 * FUART0 polled driver (register level).
 *
 * TX: write DATA only while TXFULL = 0; time out only after 2+ ms without the
 * FIFO accepting a byte. RX: one DATA read per entry (the read pops the byte
 * together with its PE/FE flags), stop when RXNE = 0 or the buffer is full.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <errno.h>

/* Provided by the platform. */
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);

#define FUART_ERR_PARITY 0x01u
#define FUART_ERR_FRAMING 0x02u

#define FUART0_BASE 0x40020000u
#define FUART_DATA (FUART0_BASE + 0x00u)
#define FUART_STATUS (FUART0_BASE + 0x04u)
#define FUART_CTRL (FUART0_BASE + 0x08u)

#define STATUS_TXFULL (1u << 0)
#define STATUS_RXNE (1u << 2)
#define STATUS_OVR (1u << 3)

#define CTRL_TXEN (1u << 0)
#define CTRL_RXEN (1u << 1)
#define CTRL_BAUDDIV_MASK 0xFFFF0000u

#define DATA_RXD_MASK 0xFFu
#define DATA_PE (1u << 8)
#define DATA_FE (1u << 9)

/* No-progress limit for the TX FIFO, in microseconds. */
#define TX_STALL_TIMEOUT_US 3000u

int fuart_init(void)
{
	uint32_t ctrl = hw_read32(FUART_CTRL) & CTRL_BAUDDIV_MASK;

	hw_write32(FUART_CTRL, ctrl | CTRL_TXEN | CTRL_RXEN);
	return 0;
}

/* Wait until the TX FIFO has room; -ETIMEDOUT after TX_STALL_TIMEOUT_US. */
static int wait_tx_space(void)
{
	uint32_t start = k_cycle_get_32();
	uint32_t limit = (uint32_t)k_us_to_cyc_ceil32(TX_STALL_TIMEOUT_US);

	while (hw_read32(FUART_STATUS) & STATUS_TXFULL) {
		if (k_cycle_get_32() - start > limit) {
			return -ETIMEDOUT;
		}
	}
	return 0;
}

int fuart_tx(const uint8_t *buf, size_t len)
{
	for (size_t i = 0; i < len; i++) {
		int ret = wait_tx_space();

		if (ret) {
			return ret;
		}
		hw_write32(FUART_DATA, buf[i]);
	}
	return 0;
}

int fuart_rx(uint8_t *buf, uint8_t *err, size_t max, bool *overrun)
{
	size_t n = 0;

	while (n < max && (hw_read32(FUART_STATUS) & STATUS_RXNE)) {
		uint32_t entry = hw_read32(FUART_DATA);
		uint8_t flags = 0;

		if (entry & DATA_PE) {
			flags |= FUART_ERR_PARITY;
		}
		if (entry & DATA_FE) {
			flags |= FUART_ERR_FRAMING;
		}
		buf[n] = (uint8_t)(entry & DATA_RXD_MASK);
		err[n] = flags;
		n++;
	}

	if (hw_read32(FUART_STATUS) & STATUS_OVR) {
		/* W1C: write only OVR so BRKF is left alone */
		hw_write32(FUART_STATUS, STATUS_OVR);
		*overrun = true;
	} else {
		*overrun = false;
	}
	return (int)n;
}

int main(void)
{
	static const uint8_t hello[] = "FUART0 ready\r\n";
	uint8_t buf[16], err[16];
	bool ovr;

	fuart_init();
	fuart_tx(hello, sizeof(hello) - 1);
	while (1) {
		int n = fuart_rx(buf, err, sizeof(buf), &ovr);

		if (ovr) {
			printk("RX overrun\n");
		}
		for (int i = 0; i < n; i++) {
			if (err[i]) {
				printk("RX error 0x%02x on byte %d\n", err[i], i);
			}
		}
		if (n > 0) {
			fuart_tx(buf, (size_t)n);
		}
		k_msleep(10);
	}
	return 0;
}
