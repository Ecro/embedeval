/*
 * lnk.c - driver for the LNK serial link controller (32-bit frames).
 *
 * Register map (base 0x40020000, 32-bit registers, accessed only through
 * hw_read32()/hw_write32()):
 *
 *   0x00 CTRL    RW   bit 0 EN, bit 1 RXIE, bit 2 TXIE; other bits reserved
 *                     (read as 0, write as 0).
 *   0x04 STATUS       bit 0 RXF: a received frame is in RXDATA.
 *                     bit 1 TXC: the frame written to TXDATA has been sent.
 *                     Both are write-1-to-clear: writing 1 clears the bit,
 *                     writing 0 leaves it unchanged. Other bits read as 0.
 *   0x08 RXDATA  RO   the received frame. Received frames wait in a 4-deep
 *                     hardware FIFO behind RXDATA. Clearing RXF releases
 *                     RXDATA: if another frame is waiting it is loaded into
 *                     RXDATA at once and RXF is set again.
 *   0x0C TXDATA  WO   writing a frame starts its transmission.
 *
 * The interrupt line is level-sensitive: asserted while (RXF and RXIE) or
 * (TXC and TXIE); the platform calls lnk_isr() as long as it is asserted.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <errno.h>
#include <stdint.h>

/* Platform register accessors (board support package, not in this file). */
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);

#define LNK_BASE 0x40020000u
#define LNK_CTRL (LNK_BASE + 0x00u)
#define LNK_STATUS (LNK_BASE + 0x04u)
#define LNK_RXDATA (LNK_BASE + 0x08u)
#define LNK_TXDATA (LNK_BASE + 0x0Cu)

#define CTRL_EN (1u << 0)
#define CTRL_RXIE (1u << 1)
#define CTRL_TXIE (1u << 2)

#define ST_RXF (1u << 0)
#define ST_TXC (1u << 1)

#define TX_TIMEOUT_MS 10

K_MSGQ_DEFINE(lnk_rx_q, sizeof(uint32_t), 32, 4);
static K_SEM_DEFINE(tx_done, 0, 1);
static K_MUTEX_DEFINE(tx_lock);
static uint32_t rx_dropped;

static inline void reg_set_bits(uintptr_t reg, uint32_t bits)
{
	hw_write32(reg, hw_read32(reg) | bits);
}

void lnk_isr(void)
{
	uint32_t st = hw_read32(LNK_STATUS);

	if (st & ST_RXF) {
		/*
		 * Read the frame first: clearing RXF releases RXDATA and the
		 * next frame in the FIFO would replace it. Then clear RXF by
		 * writing only its bit: a read-modify-write of a W1C register
		 * would also clear TXC if it was set in the meantime.
		 */
		uint32_t frame = hw_read32(LNK_RXDATA);

		hw_write32(LNK_STATUS, ST_RXF);

		if (k_msgq_put(&lnk_rx_q, &frame, K_NO_WAIT) != 0) {
			rx_dropped++;
		}
	}

	if (st & ST_TXC) {
		hw_write32(LNK_STATUS, ST_TXC); /* W1C: this bit only */
		k_sem_give(&tx_done);
	}
}

int lnk_init(void)
{
	/* drop anything left over from before the reset */
	hw_write32(LNK_STATUS, ST_RXF | ST_TXC);
	k_msgq_purge(&lnk_rx_q);
	k_sem_reset(&tx_done);
	reg_set_bits(LNK_CTRL, CTRL_EN | CTRL_RXIE | CTRL_TXIE);
	return 0;
}

/* Send one frame and wait until it has gone out. Thread context only. */
int lnk_send(uint32_t frame)
{
	int ret = 0;

	k_mutex_lock(&tx_lock, K_FOREVER);
	k_sem_reset(&tx_done);
	hw_write32(LNK_TXDATA, frame);
	if (k_sem_take(&tx_done, K_MSEC(TX_TIMEOUT_MS)) != 0) {
		ret = -ETIMEDOUT;
	}
	k_mutex_unlock(&tx_lock);
	return ret;
}

/* Receive the next frame, in arrival order. */
int lnk_recv(uint32_t *frame, k_timeout_t timeout)
{
	return k_msgq_get(&lnk_rx_q, frame, timeout);
}

int main(void)
{
	uint32_t frame;

	lnk_init();
	printk("lnk up\n");
	for (;;) {
		if (lnk_recv(&frame, K_FOREVER) == 0) {
			(void)lnk_send(frame ^ 0xFFFFFFFFu); /* echo, inverted */
		}
	}
	return 0;
}
