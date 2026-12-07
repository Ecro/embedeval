/* Hidden behaviour tests for sensor-driver-003 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/drivers/emul.h>
#include <zephyr/drivers/emul_sensor.h>

int read_accel_xyz(const struct device *dev, struct sensor_value xyz[3]);

static const struct device *const dev = DEVICE_DT_GET(DT_NODELABEL(accel_sensor));
static const struct emul *const emul = EMUL_DT_GET(DT_NODELABEL(accel_sensor));

/* m/s^2 * 1e6 */
static void set_axis(enum sensor_channel ch, int64_t micro)
{
	/* q31 with shift 5: value = q * 2^5 / 2^31 */
	q31_t q = (q31_t)(micro * ((int64_t)1 << 26) / 1000000);
	struct sensor_chan_spec spec = {.chan_type = ch, .chan_idx = 0};

	zassert_ok(emul_sensor_backend_set_channel(emul, spec, &q, 5));
}

static int64_t micro(const struct sensor_value *v)
{
	return (int64_t)v->val1 * 1000000 + v->val2;
}

static void expect_reading(int64_t x, int64_t y, int64_t z)
{
	struct sensor_value xyz[3];

	set_axis(SENSOR_CHAN_ACCEL_X, x);
	set_axis(SENSOR_CHAN_ACCEL_Y, y);
	set_axis(SENSOR_CHAN_ACCEL_Z, z);
	zassert_ok(read_accel_xyz(dev, xyz));
	int64_t want[3] = {x, y, z};

	for (int i = 0; i < 3; i++) {
		int64_t d = micro(&xyz[i]) - want[i];

		zassert_true(d < 20000 && d > -20000,
			     "axis %d: read %d.%06d, sensor shows %lld micro-m/s^2", i,
			     xyz[i].val1, xyz[i].val2, (long long)want[i]);
	}
}

ZTEST(sensor_driver_003, test_axes_in_order)
{
	zassert_true(device_is_ready(dev));
	expect_reading(1500000, -2250000, 9750000);
	/* a fresh measurement each call, not a stale one */
	expect_reading(-3000000, 4500000, -1000000);
}

ZTEST_SUITE(sensor_driver_003, NULL, NULL, NULL, NULL, NULL);
