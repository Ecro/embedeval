Write a Zephyr RTOS application that reads all three acceleration axes from an accelerometer with a single fetch.

Requirements:
1. Include zephyr/kernel.h, zephyr/device.h, zephyr/drivers/sensor.h
2. Get the accelerometer device using DEVICE_DT_GET(DT_NODELABEL(accel_sensor))
3. Verify the sensor device is available before reading
4. Implement `int read_accel_xyz(const struct device *dev, struct sensor_value xyz[3]);`, which takes one measurement and stores X, Y and Z in xyz[0], xyz[1] and xyz[2]. It returns 0 on success or a negative value. Give it external linkage (not `static`): the grader's tests call it. Inside it:
   a. Call sensor_sample_fetch(dev) ONCE and check the return value
   b. Read all three channels by calling sensor_channel_get() three times — for SENSOR_CHAN_ACCEL_X, SENSOR_CHAN_ACCEL_Y, and SENSOR_CHAN_ACCEL_Z — one struct sensor_value for each axis
5. In main(), in a loop:
   a. Call read_accel_xyz()
   b. Print all three values: "Accel X: %d.%06d  Y: %d.%06d  Z: %d.%06d"
   c. Sleep for 100 milliseconds
6. Handle errors from sensor_sample_fetch and sensor_channel_get with printk

The key requirement is calling sensor_sample_fetch() only once per measurement cycle, then reading all three channels from that single snapshot.

Common mistakes: calling sensor_sample_fetch three times (once per channel), using the wrong SENSOR_CHAN enum (e.g., SENSOR_CHAN_ACCEL_XYZ instead of individual axes), not storing all three values before printing.

Output ONLY the complete C source file.
