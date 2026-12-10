/*
 * board.h - board wiring for the sensor board (implemented by board code).
 *
 * TMP0 (temperature sensor) sits on I2C1 at address 0x48; its DRDY output
 * goes to a GPIO interrupt.
 */
#ifndef BOARD_H
#define BOARD_H

#define BOARD_TMP0_I2C_ADDR 0x48

/*
 * Install the handler for TMP0's DRDY interrupt (replaces any previous one).
 * The handler runs in interrupt context, once per rising edge of DRDY.
 * Returns 0.
 */
int board_tmp0_drdy_attach(void (*handler)(void *arg), void *arg);

#endif /* BOARD_H */
