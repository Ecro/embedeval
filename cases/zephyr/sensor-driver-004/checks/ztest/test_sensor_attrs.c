/* Hidden behaviour tests for sensor-driver-004 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/sensor.h>

int sensor_configure(const struct device *dev);

static const struct device *const dev = DEVICE_DT_GET(DT_NODELABEL(my_sensor));

ZTEST(sensor_driver_004, test_attributes_read_back)
{
	struct sensor_value v;
	struct sensor_value two_g;

	zassert_true(device_is_ready(dev));
	/* start from a different state so a no-op cannot pass */
	sensor_g_to_ms2(2, &two_g);
	zassert_ok(sensor_attr_set(dev, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_FULL_SCALE, &two_g));
	v.val1 = 25;
	v.val2 = 0;
	zassert_ok(sensor_attr_set(dev, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_SAMPLING_FREQUENCY, &v));

	zassert_ok(sensor_configure(dev));

	zassert_ok(sensor_attr_get(dev, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_SAMPLING_FREQUENCY, &v));
	zassert_equal(v.val1, 100, "sampling frequency is %d.%06d Hz", v.val1, v.val2);

	zassert_ok(sensor_attr_get(dev, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_FULL_SCALE, &v));
	/* +-4 g = 39.2266 m/s^2 */
	zassert_equal(v.val1, 39, "full scale is %d.%06d m/s^2, not 4 g", v.val1, v.val2);
}

ZTEST_SUITE(sensor_driver_004, NULL, NULL, NULL, NULL, NULL);
