/*
 * board.h - devices of the sensor board, registered with the device model.
 *
 *   "spi0"      SPI controller (mode 0, 8 MHz). No deps.
 *   "vdd_sens"  load switch feeding the sensor rail. No deps. While it is
 *               suspended the rail is unpowered, and every chip on the
 *               rail loses its register contents (back to reset values
 *               when power returns). Drivers of chips on the rail list it
 *               in their deps and restore their chip's configuration in
 *               pm_resume(). pm_resume() of vdd_sens returns once the
 *               rail is stable.
 *
 * Units: accelerations are exchanged in milli-g (int32_t) throughout the
 * firmware; temperatures in milli-degrees Celsius.
 */
#ifndef BOARD_H
#define BOARD_H

#include <stddef.h>
#include <stdint.h>
#include "devmodel.h"

/* Registers "spi0" and "vdd_sens". */
int board_devices_register(void);

/*
 * One full-duplex transfer of len bytes on spi0 with the chip select held
 * for the whole transfer: tx[i] is shifted out while rx[i] is shifted in.
 * rx may be NULL. bus must be the "spi0" device and must be active (its
 * PM usage count above zero); otherwise the transfer is refused with
 * -EIO and recorded as misuse. Returns 0 or a negative errno from the
 * controller (-EIO on a bus error; the transfer may be retried).
 * Thread context only.
 */
int spi_bus_xfer(struct pdev *bus, const uint8_t *tx, uint8_t *rx, size_t len);

/* Implemented by the platform layer; drivers never call these directly. */
int plat_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t len);
void plat_rail_set(bool on);

#endif /* BOARD_H */
