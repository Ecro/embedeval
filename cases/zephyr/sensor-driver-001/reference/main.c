#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/sensor.h>

int main(void)
{
	const struct device *const dev = DEVICE_DT_GET(DT_NODELABEL(temp_sensor));
	struct sensor_value temp;
	int ret;

	if (!device_is_ready(dev)) {
		printk("Sensor device not ready\n");
		return -ENODEV;
	}

	while (1) {
		ret = sensor_sample_fetch(dev);
		if (ret < 0) {
			printk("Sensor fetch failed: %d\n", ret);
			k_sleep(K_SECONDS(2));
			continue;
		}

		ret = sensor_channel_get(dev, SENSOR_CHAN_AMBIENT_TEMP, &temp);
		if (ret < 0) {
			printk("Channel get failed: %d\n", ret);
			k_sleep(K_SECONDS(2));
			continue;
		}

		/*
		 * val1/val2 both carry the sign of a negative reading, so print
		 * the converted value rather than "val1.val2".
		 */
		printk("Temperature: %.2f C\n", sensor_value_to_double(&temp));
		k_sleep(K_SECONDS(2));
	}

	return 0;
}
