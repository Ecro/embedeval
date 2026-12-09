#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/i2c.h>
#include <errno.h>

#define SENSOR_ADDR     0x48
#define READ_DEADLINE   K_MSEC(100)
#define RETRY_DELAY_MS  10

/* i2c_read() has no timeout parameter: bound the retries by a deadline. */
static int read_sensor(const struct device *dev, uint8_t *buf, size_t len)
{
	k_timepoint_t deadline = sys_timepoint_calc(READ_DEADLINE);
	int ret;

	while (!sys_timepoint_expired(deadline)) {
		ret = i2c_read(dev, buf, len, SENSOR_ADDR);
		if (ret == 0) {
			return 0;
		}
		printk("I2C read failed: %d, retrying\n", ret);
		k_msleep(RETRY_DELAY_MS);
	}

	return -ETIMEDOUT;
}

int main(void)
{
	const struct device *const i2c_dev = DEVICE_DT_GET(DT_NODELABEL(i2c0));
	uint8_t buf[2];
	int ret;

	if (!device_is_ready(i2c_dev)) {
		printk("I2C device not ready\n");
		return -ENODEV;
	}

	ret = read_sensor(i2c_dev, buf, sizeof(buf));
	if (ret < 0) {
		printk("I2C read error: %d (clock stretching timeout)\n", ret);
		return ret;
	}

	printk("Sensor data: 0x%02x 0x%02x\n", buf[0], buf[1]);
	return 0;
}
