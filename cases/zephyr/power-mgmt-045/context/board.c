/* board.c - spi0 and the vdd_sens rail switch. */
#include <errno.h>
#include <stdbool.h>
#include <zephyr/kernel.h>
#include "board.h"

static K_MUTEX_DEFINE(spi_lock);

static int no_init(struct pdev *dev) { return 0; }

static struct pdev spi0 = {.name = "spi0", .init = no_init};

int spi_bus_xfer(struct pdev *bus, const uint8_t *tx, uint8_t *rx, size_t len)
{
	if (bus != &spi0 || dm_get("spi0") != bus || k_is_in_isr()) {
		dm_misuse("spi_bus_xfer() on an uninitialised bus or from ISR");
		return -EIO;
	}
	if (dm_pm_count(bus) == 0) {
		dm_misuse("spi_bus_xfer() while spi0 is suspended");
		return -EIO;
	}
	k_mutex_lock(&spi_lock, K_FOREVER);
	int err = plat_spi_xfer(tx, rx, len);

	k_mutex_unlock(&spi_lock);
	return err;
}

static int rail_resume(struct pdev *dev)
{
	plat_rail_set(true);
	k_sleep(K_MSEC(2)); /* soft-start ramp */
	return 0;
}

static int rail_suspend(struct pdev *dev)
{
	plat_rail_set(false);
	return 0;
}

static struct pdev vdd_sens = {
	.name = "vdd_sens",
	.init = rail_suspend, /* starts switched off */
	.pm_resume = rail_resume,
	.pm_suspend = rail_suspend,
};

int board_devices_register(void)
{
	int err = dm_register(&spi0);

	return err ? err : dm_register(&vdd_sens);
}
