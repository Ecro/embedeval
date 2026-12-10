/*
 * Driver for a hot-pluggable I2C temperature probe.
 *
 * - A probe that was unplugged and plugged back comes up in standby with a
 *   zero result register. The driver checks CTRL.RUN on every read, so a
 *   swap is noticed even when no transfer failed, and re-configures it.
 * - A result is used only when DRDY says a conversion completed since the
 *   last one was read: the power-up 0x0000 is never reported as 0 degC.
 * - A failed transfer never yields a value, and a result outside the probe's
 *   measurement range (a corrupted read) is rejected; nothing is latched, so
 *   the next call tries again.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>

#define REG_WHO_AM_I 0x0Fu
#define REG_CTRL     0x20u
#define REG_STATUS   0x27u
#define REG_TEMP_L   0x28u

#define WHO_AM_I_VAL 0xA7u
#define CTRL_RUN     0x01u
#define STATUS_DRDY  0x01u

#define RAW_PER_DEGC 128
#define RAW_MIN      (-40 * RAW_PER_DEGC)
#define RAW_MAX      (125 * RAW_PER_DEGC)

#define DRDY_POLL_MS    4
#define DRDY_POLL_TRIES 4 /* > one 10 ms conversion period */

int probe_i2c_read(uint8_t reg, uint8_t *buf, size_t len);
int probe_i2c_write(uint8_t reg, uint8_t val);

static bool configured;

static int configure(void)
{
	uint8_t id;
	int err;

	configured = false;
	err = probe_i2c_read(REG_WHO_AM_I, &id, 1);
	if (err != 0) {
		return err;
	}
	if (id != WHO_AM_I_VAL) {
		return -ENODEV;
	}
	err = probe_i2c_write(REG_CTRL, CTRL_RUN);
	if (err != 0) {
		return err;
	}
	configured = true;
	return 0;
}

int tsens_init(void)
{
	return configure();
}

int tsens_read(int32_t *mdeg_c)
{
	uint8_t ctrl;
	uint8_t status = 0;
	uint8_t d[2];
	int err;

	if (!configured) {
		err = configure();
		if (err != 0) {
			return err;
		}
	}

	/* A probe that was swapped since the last call is back in standby. */
	err = probe_i2c_read(REG_CTRL, &ctrl, 1);
	if (err != 0) {
		configured = false;
		return err;
	}
	if ((ctrl & CTRL_RUN) == 0u) {
		err = configure();
		if (err != 0) {
			return err;
		}
	}

	for (int i = 0; i < DRDY_POLL_TRIES; i++) {
		err = probe_i2c_read(REG_STATUS, &status, 1);
		if (err != 0) {
			configured = false;
			return err;
		}
		if (status & STATUS_DRDY) {
			break;
		}
		k_msleep(DRDY_POLL_MS);
	}
	if ((status & STATUS_DRDY) == 0u) {
		return -EAGAIN;
	}

	err = probe_i2c_read(REG_TEMP_L, d, sizeof(d));
	if (err != 0) {
		configured = false;
		return err;
	}

	int16_t raw = (int16_t)((uint16_t)d[0] | ((uint16_t)d[1] << 8));

	if (raw < RAW_MIN || raw > RAW_MAX) {
		return -ERANGE;
	}
	*mdeg_c = (int32_t)raw * 1000 / RAW_PER_DEGC;
	return 0;
}

int main(void)
{
	int32_t t;

	tsens_init();
	for (int i = 0; i < 5; i++) {
		k_msleep(100);
		if (tsens_read(&t) == 0) {
			printk("temperature %d mdegC\n", t);
		} else {
			printk("no reading\n");
		}
	}
	return 0;
}
