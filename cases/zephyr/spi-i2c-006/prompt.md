Write a Zephyr RTOS application that reads data from a slow I2C sensor device that uses clock stretching.

Requirements:
1. Get the I2C bus device using DEVICE_DT_GET(DT_NODELABEL(i2c0))
2. Verify the device is initialized and ready before use
3. Define sensor I2C address as 0x48
4. Read 2 bytes from the sensor using i2c_read() in a retry loop. i2c_read() takes no timeout argument, so bound the whole read with a 100 ms deadline (K_MSEC(100)): retry a failed read after a short delay, and stop retrying once the deadline has passed
5. Do NOT call a non-existent i2c_set_timeout() function
6. If the deadline passes without a successful read, print an error message and return -ETIMEDOUT from main()
7. If read succeeds, print the two raw bytes and return 0 from main()
8. Never wait with K_FOREVER — clock stretching devices can hang the bus indefinitely

Use the Zephyr I2C API: i2c_read, DEVICE_DT_GET, DT_NODELABEL.

Include proper headers: zephyr/kernel.h, zephyr/device.h, zephyr/drivers/i2c.h, errno.h.

Output ONLY the complete C source file.
