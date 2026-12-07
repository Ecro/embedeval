#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/sensor.h>

int read_accel_xyz(const struct device *dev, struct sensor_value xyz[3])
{
	int ret = sensor_sample_fetch(dev);

	if (ret < 0) {
		printk("sensor_sample_fetch failed: %d\n", ret);
		return ret;
	}

	ret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_X, &xyz[0]);
	if (ret < 0) {
		printk("channel_get ACCEL_X failed: %d\n", ret);
		return ret;
	}

	ret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Y, &xyz[1]);
	if (ret < 0) {
		printk("channel_get ACCEL_Y failed: %d\n", ret);
		return ret;
	}

	ret = sensor_channel_get(dev, SENSOR_CHAN_ACCEL_Z, &xyz[2]);
	if (ret < 0) {
		printk("channel_get ACCEL_Z failed: %d\n", ret);
		return ret;
	}

	return 0;
}

int main(void)
{
	const struct device *const dev = DEVICE_DT_GET(DT_NODELABEL(accel_sensor));
	struct sensor_value accel[3];

	if (!device_is_ready(dev)) {
		printk("Accelerometer not ready\n");
		return -ENODEV;
	}

	while (1) {
		if (read_accel_xyz(dev, accel) == 0) {
			printk("Accel X: %d.%06d  Y: %d.%06d  Z: %d.%06d\n",
			       accel[0].val1, accel[0].val2,
			       accel[1].val1, accel[1].val2,
			       accel[2].val1, accel[2].val2);
		}
		k_sleep(K_MSEC(100));
	}

	return 0;
}
