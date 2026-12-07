Write a Zephyr Device Tree overlay that adds a BMP388 pressure sensor (compatible "bosch,bmp388") at I2C address 0x76 on the i2c0 bus. Its interrupt output is wired to gpio0 pin 15 and is active low. Enable the sensor node and the bus (status "okay").

Output ONLY the Device Tree overlay (.overlay file content).
