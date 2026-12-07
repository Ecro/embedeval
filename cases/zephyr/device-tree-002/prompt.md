Write a Zephyr Device Tree overlay that adds an external SPI NOR flash (compatible "jedec,spi-nor") on the spi1 bus. The flash is on chip select 0, runs at up to 1 MHz, and is a 1 MiB (8 Mbit) part. Enable both the flash node and the spi1 bus (status "okay").

Output ONLY the Device Tree overlay (.overlay file content).
