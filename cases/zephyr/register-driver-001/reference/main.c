/*
 * TMR0 timer/counter driver (register level).
 *
 * All peripheral access goes through the platform accessors hw_read32() and
 * hw_write32(); CTRL is always read-modify-written so that IRQEN and DBGFRZ,
 * which other software owns, survive every driver call.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>

/* Provided by the platform. */
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);

#define TMR0_BASE 0x40010000u
#define TMR0_CTRL (TMR0_BASE + 0x00u)
#define TMR0_LOAD (TMR0_BASE + 0x04u)
#define TMR0_CNT (TMR0_BASE + 0x08u)
#define TMR0_STATUS (TMR0_BASE + 0x0Cu)

#define CTRL_EN (1u << 0)
#define CTRL_MODE_SHIFT 1
#define CTRL_MODE_MASK (0x3u << CTRL_MODE_SHIFT)
#define CTRL_PRESC_SHIFT 8
#define CTRL_PRESC_MASK (0xFFu << CTRL_PRESC_SHIFT)
#define CTRL_IRQEN (1u << 3)
#define CTRL_DBGFRZ (1u << 16)
/* Bits the driver may keep when it rewrites CTRL; everything else is reserved. */
#define CTRL_DEFINED (CTRL_EN | CTRL_MODE_MASK | CTRL_IRQEN | CTRL_PRESC_MASK | CTRL_DBGFRZ)

#define STATUS_OVF (1u << 0)
#define STATUS_ACTIVE (1u << 8)

/* Each accessor call takes ~1 us: 3000 polls bound the wait to ~3 ms. */
#define ACTIVE_POLL_LIMIT 3000

enum tmr_mode {
	TMR_MODE_FREE_RUN = 0,
	TMR_MODE_PERIODIC = 1,
	TMR_MODE_ONE_SHOT = 2,
};

static uint32_t ctrl_read(void)
{
	return hw_read32(TMR0_CTRL) & CTRL_DEFINED;
}

static int wait_inactive(void)
{
	for (int i = 0; i < ACTIVE_POLL_LIMIT; i++) {
		if ((hw_read32(TMR0_STATUS) & STATUS_ACTIVE) == 0) {
			return 0;
		}
	}
	return -ETIMEDOUT;
}

int tmr_configure(enum tmr_mode mode, uint32_t divider, uint32_t load)
{
	uint32_t ctrl;
	int ret;

	if ((mode != TMR_MODE_FREE_RUN && mode != TMR_MODE_PERIODIC &&
	     mode != TMR_MODE_ONE_SHOT) ||
	    divider < 1 || divider > 256) {
		return -EINVAL;
	}

	ctrl = ctrl_read();
	if (ctrl & CTRL_EN) {
		hw_write32(TMR0_CTRL, ctrl & ~CTRL_EN);
	}
	ret = wait_inactive();
	if (ret) {
		return ret;
	}

	ctrl = ctrl_read() & ~(CTRL_EN | CTRL_MODE_MASK | CTRL_PRESC_MASK);
	ctrl |= ((uint32_t)mode << CTRL_MODE_SHIFT) & CTRL_MODE_MASK;
	ctrl |= ((divider - 1u) << CTRL_PRESC_SHIFT) & CTRL_PRESC_MASK;
	hw_write32(TMR0_CTRL, ctrl);
	hw_write32(TMR0_LOAD, load);
	return 0;
}

int tmr_start(void)
{
	hw_write32(TMR0_CTRL, ctrl_read() | CTRL_EN);
	return 0;
}

int tmr_stop(void)
{
	hw_write32(TMR0_CTRL, ctrl_read() & ~CTRL_EN);
	return wait_inactive();
}

uint32_t tmr_read(void)
{
	return hw_read32(TMR0_CNT);
}

bool tmr_take_overflow(void)
{
	if ((hw_read32(TMR0_STATUS) & STATUS_OVF) == 0) {
		return false;
	}
	/* W1C: write only the OVF bit so no other flag is cleared */
	hw_write32(TMR0_STATUS, STATUS_OVF);
	return true;
}

int main(void)
{
	int ret = tmr_configure(TMR_MODE_PERIODIC, 100, 9999);

	if (ret) {
		printk("tmr_configure failed: %d\n", ret);
		return 0;
	}
	tmr_start();
	for (int i = 0; i < 5; i++) {
		k_msleep(100);
		printk("CNT=%u overflow=%d\n", tmr_read(), tmr_take_overflow());
	}
	tmr_stop();
	return 0;
}
