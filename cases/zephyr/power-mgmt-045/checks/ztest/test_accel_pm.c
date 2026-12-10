/* Hidden behaviour tests for power-mgmt-045 (not shown to the model).
 *
 * plat_spi_xfer()/plat_rail_set() are the platform under board.c: a
 * behavioural model of the XA-3 accelerometer from the prompt on the
 * vdd_sens rail (registers back to reset values while the rail is off)
 * plus fault injection. Convention breaches of the project files are
 * counted by devmodel.c (dm_misuse_count()); breaches of the datasheet by
 * the chip model below.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "devmodel.h"
#include "board.h"

int accel_register(void);
int accel_read_mg(int32_t xyz_mg[3]);

#define REG_WHO_AM_I 0x0F
#define REG_CTRL 0x20
#define REG_OUT 0x28
#define CTRL_ACTIVE_100HZ_8G ((4u << 4) | (2u << 2))

static struct {
	bool rail;
	uint8_t ctrl;
	int32_t accel_mg[3];
	int xfers;
	int fail_at; /* transfer number (1-based, counted from xfers) to fail */
	int whoami_reads;
	int data_reads;
	uint8_t ctrl_at_data_read;
	int rail_on_events;
	int bad;
	char first_bad[120];
} chip;

static void violation(const char *fmt, int a)
{
	if (chip.bad++ == 0) {
		snprintf(chip.first_bad, sizeof(chip.first_bad), fmt, a);
	}
}

void plat_rail_set(bool on)
{
	if (on && !chip.rail) {
		chip.rail_on_events++;
	}
	if (!on) {
		chip.ctrl = 0x00; /* datasheet reset value; contents lost */
	}
	chip.rail = on;
}

static int fs_mg(void)
{
	static const int fs[4] = {2000, 4000, 8000, 16000};

	return fs[(chip.ctrl >> 2) & 3];
}

static uint8_t reg_read(uint8_t addr)
{
	if (addr == REG_WHO_AM_I) {
		return 0x5A;
	}
	if (addr == REG_CTRL) {
		return chip.ctrl;
	}
	if (addr >= REG_OUT && addr <= REG_OUT + 5) {
		int axis = (addr - REG_OUT) / 2;
		int32_t raw = 0;

		if (chip.ctrl >> 4) {
			raw = (int32_t)((int64_t)chip.accel_mg[axis] * 32768 / fs_mg());
			raw = CLAMP(raw, -32768, 32767);
		}
		return (addr - REG_OUT) & 1 ? (uint8_t)((uint16_t)raw >> 8)
					    : (uint8_t)raw;
	}
	violation("read of reserved register 0x%02x", addr);
	return 0;
}

int plat_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t len)
{
	chip.xfers++;
	if (chip.fail_at && chip.xfers == chip.fail_at) {
		chip.fail_at = 0;
		return -EIO;
	}
	if (len == 0 || tx == NULL) {
		violation("empty SPI transfer (%d)", (int)len);
		return 0;
	}
	if (!chip.rail) {
		/* prompt: the chip is powered from vdd_sens */
		violation("SPI transfer to the chip while vdd_sens is off (cmd 0x%02x)", tx[0]);
		if (rx) {
			memset(rx, 0, len);
		}
		return 0;
	}
	uint8_t addr = tx[0] & 0x7F;
	bool read = tx[0] & 0x80;

	if (rx) {
		rx[0] = 0xFF;
	}
	if (read) {
		if (addr == REG_WHO_AM_I) {
			chip.whoami_reads++;
		}
		if (addr >= REG_OUT && addr <= REG_OUT + 5) {
			chip.data_reads++;
			chip.ctrl_at_data_read = chip.ctrl;
		}
		for (size_t i = 1; i < len; i++) {
			uint8_t v = reg_read(addr + i - 1);

			if (rx) {
				rx[i] = v;
			}
		}
		return 0;
	}
	for (size_t i = 1; i < len; i++) {
		uint8_t a = addr + i - 1;

		if (a != REG_CTRL) {
			violation("write to register 0x%02x (only CTRL is writable)", a);
			continue;
		}
		/* datasheet: CTRL bits 1:0 are written as 0 */
		if (tx[i] & 0x03) {
			violation("CTRL written with reserved bits: 0x%02x", tx[i]);
		}
		chip.ctrl = tx[i] & 0xFC;
	}
	return 0;
}

static int init_ret = 1, reg_ret = 1, board_ret = 1;
static int misuse_after_init, bad_after_init, whoami_in_init;

static struct pdev *dev_accel, *dev_spi, *dev_rail;
static bool test_holds_rail;

static void init_once(void)
{
	static bool done;

	if (done) {
		return;
	}
	done = true;
	/* prompt: accel_register() may be called before board_devices_register();
	 * the device model orders init by declared deps.
	 */
	reg_ret = accel_register();
	board_ret = board_devices_register();
	init_ret = dm_init_all();
	misuse_after_init = dm_misuse_count();
	bad_after_init = chip.bad;
	whoami_in_init = chip.whoami_reads;
	dev_accel = dm_get("accel0");
	dev_spi = dm_get("spi0");
	dev_rail = dm_get("vdd_sens");
}

static void before(void *f)
{
	ARG_UNUSED(f);
	init_once();
	chip.fail_at = 0;
	memset(chip.accel_mg, 0, sizeof(chip.accel_mg));
}

#define assert_clean()                                                                    \
	do {                                                                              \
		zassert_equal(dm_misuse_count(), 0, "device-model misuse: %s",               \
			      dm_misuse_first());                                         \
		zassert_equal(chip.bad, 0, "%d chip violation(s), first: %s", chip.bad,   \
			      chip.first_bad);                                            \
	} while (0)

/* devmodel.h: drivers hold no count while idle, a device nobody uses ends
 * up suspended (so the rail is switched off).
 */
#define assert_idle()                                                                     \
	do {                                                                              \
		zassert_equal(dm_pm_count(dev_accel), 0, "accel0 count %d while idle",       \
			      dm_pm_count(dev_accel));                                    \
		zassert_equal(dm_pm_count(dev_spi), 0, "spi0 count %d while idle",           \
			      dm_pm_count(dev_spi));                                      \
		zassert_equal(dm_pm_count(dev_rail), 0, "vdd_sens count %d while idle",      \
			      dm_pm_count(dev_rail));                                     \
		zassert_false(chip.rail, "vdd_sens left on while nothing is in use");      \
	} while (0)

static void assert_near(const int32_t got[3], const int32_t want[3])
{
	for (int i = 0; i < 3; i++) {
		/* prompt: milli-g, any rounding within 1 mg */
		zassert_true(abs(got[i] - want[i]) <= 1, "axis %d: %d mg, want %d mg", i,
			     got[i], want[i]);
	}
}

/* Prompt: register (before or after the board devices), init reads WHO_AM_I;
 * devmodel.h: init only after deps, deps suspended during init(), hardware
 * only touched while active, init() leaves the counts as it found them.
 */
ZTEST(accel_pm, test_1_init)
{
	zassert_equal(reg_ret, 0, "accel_register() returned %d", reg_ret);
	zassert_equal(board_ret, 0, "board_devices_register() returned %d", board_ret);
	zassert_equal(misuse_after_init, 0, "misuse during init: %s", dm_misuse_first());
	zassert_equal(bad_after_init, 0, "chip violation during init: %s", chip.first_bad);
	zassert_equal(init_ret, 0, "dm_init_all() returned %d", init_ret);
	zassert_not_null(dev_accel, "accel0 is not ready after dm_init_all()");
	zassert_true(whoami_in_init >= 1, "init() did not read WHO_AM_I from the powered chip");
	assert_idle();
}

/* Prompt: one reading in milli-g at 100 Hz / ±8 g (5000 mg is beyond ±4 g). */
ZTEST(accel_pm, test_2_read_scaled)
{
	const int32_t want[3] = {5000, -1234, 981};
	int32_t got[3] = {0};

	zassert_not_null(dev_accel, "accel0 not ready");
	memcpy(chip.accel_mg, want, sizeof(want));
	int ret = accel_read_mg(got);

	zassert_equal(ret, 0, "accel_read_mg() returned %d", ret);
	assert_near(got, want);
	zassert_equal(chip.ctrl_at_data_read, CTRL_ACTIVE_100HZ_8G,
		      "CTRL was 0x%02x while reading data, want 100 Hz / 8 g (0x%02x)",
		      chip.ctrl_at_data_read, CTRL_ACTIVE_100HZ_8G);
	assert_clean();
	assert_idle();
}

/* board.h: the rail goes off when idle and the chip forgets its registers;
 * every later reading must still be right.
 */
ZTEST(accel_pm, test_3_reads_across_rail_cycles)
{
	const int32_t vals[4][3] = {
		{7000, 0, -7000}, {-6500, 3999, 1}, {120, -4100, 7990}, {0, 0, 1000}};

	zassert_not_null(dev_accel, "accel0 not ready");
	for (int r = 0; r < 4; r++) {
		int32_t got[3] = {0};
		int on_before = chip.rail_on_events;

		memcpy(chip.accel_mg, vals[r], sizeof(vals[r]));
		zassert_equal(accel_read_mg(got), 0, "reading %d failed", r);
		zassert_true(chip.rail_on_events > on_before, "rail not powered for reading %d", r);
		assert_near(got, vals[r]);
		assert_clean();
		assert_idle();
	}
}

/* Prompt: whenever the driver's device is suspended the chip is in
 * power-down, even when the rail stays on because another chip holds it.
 */
ZTEST(accel_pm, test_4_suspended_chip_powered_down_on_shared_rail)
{
	const int32_t want[3] = {-3000, 2500, 6000};
	int32_t got[3] = {0};

	zassert_not_null(dev_accel, "accel0 not ready");
	zassert_equal(pm_get(dev_rail), 0, "test could not hold vdd_sens");
	test_holds_rail = true;
	memcpy(chip.accel_mg, want, sizeof(want));
	for (int r = 0; r < 2; r++) {
		zassert_equal(accel_read_mg(got), 0, "reading %d failed", r);
		assert_near(got, want);
		zassert_true(chip.rail, "rail went off while another user held it");
		zassert_equal(chip.ctrl >> 4, 0,
			      "chip left at ODR %u after the read (driver's device suspended)",
			      chip.ctrl >> 4);
		zassert_equal(dm_pm_count(dev_accel), 0, "accel0 count %d after the read",
			      dm_pm_count(dev_accel));
	}
	test_holds_rail = false;
	zassert_equal(pm_put(dev_rail), 0, "test could not release vdd_sens");
	assert_clean();
	assert_idle();
}

/* Prompt: a failed SPI transfer needed for the reading (including restoring
 * the configuration) is returned as a negative errno; devmodel.h: counts
 * balanced on every path, a failed pm_get() is not balanced with pm_put().
 * board.h allows retrying, so a reading that still succeeds must be right.
 */
ZTEST(accel_pm, test_5_bus_errors_keep_pm_balanced)
{
	const int32_t want[3] = {2222, -5555, 333};

	zassert_not_null(dev_accel, "accel0 not ready");
	memcpy(chip.accel_mg, want, sizeof(want));
	for (int n = 1; n <= 4; n++) {
		int32_t got[3] = {0};

		chip.fail_at = chip.xfers + n;
		int ret = accel_read_mg(got);

		chip.fail_at = 0;
		zassert_true(ret == 0 || ret == -EIO, "fault at transfer %d: returned %d", n, ret);
		if (ret == 0) {
			assert_near(got, want);
		}
		assert_clean();
		assert_idle();
	}
	int32_t got[3];

	/* and the driver recovers */
	memset(got, 0, sizeof(got));
	zassert_equal(accel_read_mg(got), 0, "reading after the faults failed");
	assert_near(got, want);
	assert_clean();
	assert_idle();
}

/* Keep one failing test from failing the next ones. */
static void after(void *f)
{
	ARG_UNUSED(f);
	if (test_holds_rail) {
		test_holds_rail = false;
		pm_put(dev_rail);
	}
}

ZTEST_SUITE(accel_pm, NULL, NULL, before, after, NULL);
