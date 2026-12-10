/* XA-3 accelerometer driver on the project device model. */
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "board.h"
#include "devmodel.h"

#define XA3_READ BIT(7)
#define XA3_WHO_AM_I 0x0F
#define XA3_WHO_AM_I_VAL 0x5A
#define XA3_CTRL 0x20
#define XA3_OUT_X_L 0x28

#define XA3_ODR_SHIFT 4
#define XA3_FS_SHIFT 2
#define XA3_ODR_100HZ 4u
#define XA3_FS_8G 2u
#define XA3_CTRL_ACTIVE ((XA3_ODR_100HZ << XA3_ODR_SHIFT) | (XA3_FS_8G << XA3_FS_SHIFT))
#define XA3_CTRL_POWER_DOWN 0x00u
#define XA3_FS_MG 8000

struct xa3_data {
	struct pdev *bus;
};

static struct xa3_data xa3;

static int xa3_write(struct pdev *dev, uint8_t reg, uint8_t val)
{
	struct xa3_data *d = dev->data;
	uint8_t tx[2] = {reg, val};

	return spi_bus_xfer(d->bus, tx, NULL, sizeof(tx));
}

static int xa3_read(struct pdev *dev, uint8_t reg, uint8_t *buf, size_t len)
{
	struct xa3_data *d = dev->data;
	uint8_t tx[1 + 6] = {XA3_READ | reg};
	uint8_t rx[1 + 6];

	if (len > 6) {
		return -EINVAL;
	}
	int err = spi_bus_xfer(d->bus, tx, rx, len + 1);

	if (err == 0) {
		memcpy(buf, &rx[1], len);
	}
	return err;
}

/* The rail may have been off: the chip is back at its reset values. */
static int xa3_pm_resume(struct pdev *dev)
{
	return xa3_write(dev, XA3_CTRL, XA3_CTRL_ACTIVE);
}

static int xa3_pm_suspend(struct pdev *dev)
{
	return xa3_write(dev, XA3_CTRL, XA3_CTRL_POWER_DOWN);
}

static int xa3_init(struct pdev *dev)
{
	struct xa3_data *d = dev->data;
	uint8_t id = 0;

	d->bus = dm_get("spi0");
	if (!d->bus) {
		return -ENODEV;
	}
	/* Devices start suspended, also during init(): power the chip for the
	 * identification read and release it again.
	 */
	int err = pm_get(dev);

	if (err) {
		return err;
	}
	err = xa3_read(dev, XA3_WHO_AM_I, &id, 1);
	pm_put(dev);
	if (err) {
		return err;
	}
	return id == XA3_WHO_AM_I_VAL ? 0 : -ENODEV;
}

static const char *const xa3_deps[] = {"spi0", "vdd_sens", NULL};

static struct pdev xa3_dev = {
	.name = "accel0",
	.deps = xa3_deps,
	.init = xa3_init,
	.pm_resume = xa3_pm_resume,
	.pm_suspend = xa3_pm_suspend,
	.data = &xa3,
};

int accel_register(void)
{
	return dm_register(&xa3_dev);
}

int accel_read_mg(int32_t xyz_mg[3])
{
	struct pdev *dev = dm_get("accel0");
	uint8_t raw[6];

	if (!dev) {
		return -ENODEV;
	}
	int err = pm_get(dev);

	if (err) {
		return err; /* nothing was taken */
	}
	err = xa3_read(dev, XA3_OUT_X_L, raw, sizeof(raw));
	pm_put(dev);
	if (err) {
		return err;
	}
	for (int i = 0; i < 3; i++) {
		int16_t v = (int16_t)(raw[2 * i] | (raw[2 * i + 1] << 8));

		xyz_mg[i] = (int32_t)v * XA3_FS_MG / 32768;
	}
	return 0;
}

int main(void)
{
	int32_t a[3];

	board_devices_register();
	accel_register();
	if (dm_init_all() != 0) {
		printk("device init failed\n");
	}
	while (1) {
		int err = accel_read_mg(a);

		if (err) {
			printk("accel read failed: %d\n", err);
		} else {
			printk("accel: x=%d y=%d z=%d mg\n", a[0], a[1], a[2]);
		}
		k_sleep(K_SECONDS(1));
	}
	return 0;
}
