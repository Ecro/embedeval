Write a Zephyr RTOS application that configures sensor attributes before reading sensor data.

Requirements:
1. Include zephyr/kernel.h, zephyr/device.h, zephyr/drivers/sensor.h
2. Get the sensor device using DEVICE_DT_GET(DT_NODELABEL(my_sensor))
3. Verify the device is initialized and ready before use
4. Implement `int sensor_configure(const struct device *dev);`, which configures two sensor attributes and returns 0 on success or a negative value. Give it external linkage (not `static`): the grader's tests call it and read the attributes back. main() calls it before reading any data:
   a. Set sampling frequency to 100 Hz:
      - Declare struct sensor_value odr = { .val1 = 100, .val2 = 0 }
      - Call sensor_attr_set(dev, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_SAMPLING_FREQUENCY, &odr)
      - Check return value; print error and return if it fails
   b. Set full-scale range to ±4 g:
      - Zephyr expresses accelerometer full scale in m/s², not in g: fill a struct sensor_value fs with 4 g converted to m/s² (sensor_g_to_ms2())
      - Call sensor_attr_set(dev, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_FULL_SCALE, &fs)
      - Check return value; print error and return if it fails
5. Print "Sensor configured: 100 Hz, 4g" after successful attribute setup
6. In a loop:
   a. Call sensor_sample_fetch(dev)
   b. Call sensor_channel_get(dev, SENSOR_CHAN_ACCEL_XYZ, val), where val is a 3-element struct sensor_value array (one per axis)
   c. Print the reading
   d. Sleep 10 milliseconds

Common mistakes: reading data before setting attributes, using wrong SENSOR_ATTR enum names, not initializing sensor_value correctly for the attribute value.

Output ONLY the complete C source file.
