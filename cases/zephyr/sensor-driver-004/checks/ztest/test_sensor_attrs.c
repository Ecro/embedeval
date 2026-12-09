/* Hidden behaviour tests for sensor-driver-004 (not shown to the model). */
#include <zephyr/ztest.h>
#include <string.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/drivers/emul.h>
#include <zephyr/drivers/i2c.h>
#include <zephyr/drivers/i2c_emul.h>
#include <zephyr/sys/printk-hooks.h>
#include "embedeval_harness.h"

int sensor_configure(const struct device *dev);

static const struct device *const dev = DEVICE_DT_GET(DT_NODELABEL(my_sensor));
static const struct emul *const emul = EMUL_DT_GET(DT_NODELABEL(my_sensor));

/* BMI160 register addresses (datasheet): ACC_CONF holds the ODR, ACC_RANGE the full scale. */
#define REG_ACC_CONF  0x40
#define REG_ACC_RANGE 0x41
#define FAIL_ALL      -1

static int fail_reg = FAIL_ALL;

/* Fails every transfer that addresses fail_reg (or every transfer); others go to the emulator. */
static int failing_transfer(const struct emul *target, struct i2c_msg *msgs, int num_msgs,
			    int addr)
{
	ARG_UNUSED(target);
	ARG_UNUSED(addr);
	if (fail_reg == FAIL_ALL) {
		return -EIO;
	}
	if (num_msgs > 0 && !(msgs[0].flags & I2C_MSG_READ) && msgs[0].len > 0 &&
	    msgs[0].buf[0] == fail_reg) {
		return -EIO;
	}
	return -ENOSYS;
}

static struct i2c_emul_api failing_api = {.transfer = failing_transfer};

static void fail_bus(int reg)
{
	fail_reg = reg;
	emul->bus.i2c->mock_api = &failing_api;
}

static void heal_bus(void)
{
	emul->bus.i2c->mock_api = NULL;
}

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

ZTEST(sensor_driver_004, test_odr_failure_reported)
{
	zassert_true(device_is_ready(dev));
	fail_bus(REG_ACC_CONF);
	int ret = sensor_configure(dev);

	heal_bus();
	zassert_true(ret < 0, "sensor_configure() returned %d although setting the ODR failed", ret);
}

ZTEST(sensor_driver_004, test_full_scale_failure_reported)
{
	zassert_true(device_is_ready(dev));
	fail_bus(REG_ACC_RANGE);
	int ret = sensor_configure(dev);

	heal_bus();
	zassert_true(ret < 0, "sensor_configure() returned %d although setting full scale failed",
		     ret);
}

static char captured[2048];
static size_t captured_len;
static printk_hook_fn_t console_hook;

static int capture_char(int c)
{
	if (captured_len < sizeof(captured) - 1) {
		captured[captured_len++] = (char)c;
	}
	return console_hook ? console_hook(c) : c;
}

/* Named to run last: it starts main(), which may keep looping until aborted. */
ZTEST(sensor_driver_004, test_success_message_only_after_success)
{
	zassert_true(device_is_ready(dev));
	captured_len = 0;
	memset(captured, 0, sizeof(captured));
	console_hook = __printk_get_hook();
	__printk_hook_install(capture_char);
	fail_bus(FAIL_ALL);

	k_tid_t tid = embedeval_start_app_main(K_PRIO_PREEMPT(0));

	if (k_thread_join(tid, K_MSEC(500)) != 0) {
		k_thread_abort(tid);
	}
	heal_bus();
	__printk_hook_install(console_hook);
	zassert_is_null(strstr(captured, "Sensor configured"),
			"main() printed the configured message although sensor_configure() failed");
}

ZTEST_SUITE(sensor_driver_004, NULL, NULL, NULL, NULL, NULL);
