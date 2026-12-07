Write a Zephyr Device Tree overlay that describes three additions to the board:

1. A BME680 environmental sensor (compatible "bosch,bme680") at I2C address 0x77 on i2c0.
2. A 2 MiB (16 Mbit) SPI NOR flash (compatible "jedec,spi-nor") on spi1, chip select 0, running at up to 8 MHz.
3. Two GPIO lines that the application drives and reads itself, with no driver bound to them: P0.04 (active high) and P0.05 (active low). Expose both to the application as a single property named ctrl-gpios.

Enable every bus you use (status "okay").

Output ONLY the Device Tree overlay (.overlay file content).
