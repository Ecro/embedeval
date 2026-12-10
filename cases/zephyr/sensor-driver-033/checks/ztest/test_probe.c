/* Hidden behaviour tests for sensor-driver-033 (not shown to the model).
 *
 * The probe is simulated behind the platform's probe_i2c_read/write: the
 * register map of the prompt, one conversion every 10 ms while CTRL.RUN is
 * set (timed from the moment RUN was set), DRDY cleared by reading TEMP_H,
 * power-up values after every plug-in. Faults: unplug (every transfer
 * fails), plug-in of a probe in its power-up state, one failed transfer,
 * one read whose TEMP_H byte is corrupted.
 *
 * Temperatures used are multiples of 1/8 degC, so the exact conversion is
 * an integer number of milli-degC; +-8 mdegC (1 LSB) is accepted.
 */
#include <zephyr/ztest.h>

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

int tsens_init(void);
int tsens_read(int32_t *mdeg_c);

#define TICKS_PER_MS  (CONFIG_SYS_CLOCK_TICKS_PER_SEC / 1000)
#define CONV_TICKS    (10 * TICKS_PER_MS)
#define CALL_GAP_MS   20
#define MAX_CALL_MS   50
#define RECOVER_MS    200
#define TOL_MDEG      8

/* ---------------- simulated probe ---------------- */

static bool present;
static uint8_t ctrl_reg;
static uint8_t status_reg;
static int16_t true_raw;
static int16_t result_reg;
static int64_t run_start;
static int64_t conv_done;
static int xfer_count;
static int nak_at = -1;
static int corrupt_hi = -1;

static void sim_update(void)
{
	if (!present || (ctrl_reg & 1u) == 0u) {
		return;
	}
	int64_t n = (k_uptime_ticks() - run_start) / CONV_TICKS;

	if (n > conv_done) {
		conv_done = n;
		result_reg = true_raw;
		status_reg |= 1u;
	}
}

static void set_temp(int16_t raw)
{
	sim_update();
	true_raw = raw;
}

static void unplug(void)
{
	sim_update();
	present = false;
}

static void plug(int16_t raw)
{
	present = true;
	ctrl_reg = 0;
	status_reg = 0;
	result_reg = 0;
	conv_done = 0;
	true_raw = raw;
}

int probe_i2c_read(uint8_t reg, uint8_t *buf, size_t len)
{
	int idx = xfer_count++;

	sim_update();
	if (!present || idx == nak_at) {
		memset(buf, 0xFF, len);
		return -EIO;
	}
	for (size_t i = 0; i < len; i++) {
		uint8_t r = (uint8_t)(reg + i);
		uint8_t v = 0;

		switch (r) {
		case 0x0F:
			v = 0xA7;
			break;
		case 0x20:
			v = ctrl_reg;
			break;
		case 0x27:
			v = status_reg;
			break;
		case 0x28:
			v = (uint8_t)((uint16_t)result_reg & 0xFFu);
			break;
		case 0x29:
			v = (uint8_t)((uint16_t)result_reg >> 8);
			status_reg &= (uint8_t)~1u;
			if (corrupt_hi >= 0) {
				v = (uint8_t)corrupt_hi;
				corrupt_hi = -1;
			}
			break;
		default:
			break;
		}
		buf[i] = v;
	}
	return 0;
}

int probe_i2c_write(uint8_t reg, uint8_t val)
{
	int idx = xfer_count++;

	sim_update();
	if (!present || idx == nak_at) {
		return -EIO;
	}
	if (reg == 0x20) {
		if ((val & 1u) && (ctrl_reg & 1u) == 0u) {
			run_start = k_uptime_ticks();
			conv_done = 0;
		}
		ctrl_reg = val & 1u;
	}
	return 0;
}

/* ---------------- helpers ---------------- */

static int32_t mdeg(int16_t raw)
{
	return (int32_t)raw * 1000 / 128;
}

static bool close_to(int32_t v, int16_t raw)
{
	int32_t d = v - mdeg(raw);

	return d >= -TOL_MDEG && d <= TOL_MDEG;
}

/* One application call: waits the application's poll gap first. */
static int app_read(int32_t *v)
{
	int64_t t0;
	int64_t dt;
	int r;

	k_msleep(CALL_GAP_MS);
	*v = INT32_MIN;
	t0 = k_uptime_ticks();
	r = tsens_read(v);
	dt = k_uptime_ticks() - t0;
	/* "It may sleep, but must return within 50 ms." */
	zassert_true(dt <= MAX_CALL_MS * TICKS_PER_MS, "tsens_read() took %d ms",
		     (int)(dt / TICKS_PER_MS));
	return r;
}

/* Every success must carry the probe's current temperature. */
static void expect_ok(int16_t raw, const char *what)
{
	int32_t v;
	int r = app_read(&v);

	zassert_equal(r, 0, "%s: tsens_read() returned %d with a working probe", what, r);
	zassert_true(close_to(v, raw), "%s: read %d mdegC, probe measures %d", what, v,
		     mdeg(raw));
}

/* Calls every 20 ms from `since`: any success must be `raw`, and one must
 * come within 200 ms ("within 200 ms after a probe is plugged in, or after a
 * disturbance ends, tsens_read() must succeed again").
 */
static void expect_recovery(int64_t since_ms, int16_t raw, const char *what)
{
	bool ok = false;

	while (k_uptime_get() - since_ms < RECOVER_MS - CALL_GAP_MS) {
		int32_t v;
		int r = app_read(&v);

		if (r == 0) {
			/* "as measured by the probe": never the power-up 0x0000, a stale
			 * value from before, or a corrupted read
			 */
			zassert_true(close_to(v, raw), "%s: read %d mdegC, probe measures %d", what,
				     v, mdeg(raw));
			ok = true;
			break;
		}
	}
	zassert_true(ok, "%s: no successful reading within %d ms", what, RECOVER_MS);
	for (int i = 0; i < 5; i++) {
		expect_ok(raw, what);
	}
}

static void boot_with_probe(int16_t raw)
{
	nak_at = -1;
	corrupt_hi = -1;
	plug(raw);
	(void)tsens_init();
}

#define C(x_eighths) ((int16_t)((x_eighths) * 16)) /* degC in 1/8 steps -> raw */

/* ---------------- tests ---------------- */

/* Function: readings in milli-degC, following the measured temperature. */
ZTEST(probe, test_1_readings_follow_temperature)
{
	boot_with_probe(C(188)); /* 23.5 degC */
	for (int i = 0; i < 5; i++) {
		expect_ok(C(188), "steady");
	}
	for (int k = 1; k <= 16; k++) {
		set_temp(C(188 + 2 * k)); /* +0.25 degC per step */
		expect_ok(C(188 + 2 * k), "rising");
	}
	for (int k = 1; k <= 8; k++) {
		set_temp(C(220 - k));
		expect_ok(C(220 - k), "falling");
	}
}

/* Condition: the probe can be unplugged at any moment. "as measured by the
 * probe at most 20 ms before the call returns": with no probe there is no
 * such value, so every call must fail (no stale value). Then a probe is
 * plugged in (power-up state): readings must come back within 200 ms.
 */
ZTEST(probe, test_2_unplug_and_replug)
{
	boot_with_probe(C(188));
	for (int i = 0; i < 3; i++) {
		expect_ok(C(188), "before unplug");
	}
	unplug();
	for (int i = 0; i < 15; i++) {
		int32_t v;
		int r = app_read(&v);

		zassert_true(r < 0, "probe unplugged: call %d returned %d (%d mdegC)", i, r, v);
	}
	plug(C(208)); /* 26 degC */
	expect_recovery(k_uptime_get(), C(208), "replugged");
}

/* Condition: a probe can be swapped "also between two tsens_read() calls":
 * no transfer fails, but the new probe is in its power-up state (standby,
 * result 0x0000). Readings must resume within 200 ms, and only with what
 * the new probe measures.
 */
ZTEST(probe, test_3_swap_between_calls)
{
	boot_with_probe(C(188));
	for (int i = 0; i < 3; i++) {
		expect_ok(C(188), "before swap");
	}
	k_msleep(5);
	unplug();
	plug(C(-99)); /* -12.375 degC */
	expect_recovery(k_uptime_get(), C(-99), "swapped probe");

	/* and a second swap, back to a warm probe */
	k_msleep(7);
	unplug();
	plug(C(300)); /* 37.5 degC */
	expect_recovery(k_uptime_get(), C(300), "swapped again");
}

/* Condition: "Electrical noise ... can make an individual transfer fail".
 * One transfer of a call fails (each position in turn): that call may fail,
 * but readings must succeed again within 200 ms, with the right value.
 */
ZTEST(probe, test_4_single_failed_transfer)
{
	boot_with_probe(C(160)); /* 20 degC */
	expect_ok(C(160), "before noise");
	for (int k = 0; k < 8; k++) {
		int32_t v;
		int r;

		nak_at = xfer_count + k;
		r = app_read(&v);
		if (r == 0) {
			zassert_true(close_to(v, C(160)), "failed transfer %d: read %d mdegC", k, v);
		}
		nak_at = -1;
		expect_recovery(k_uptime_get(), C(160), "after one failed transfer");
	}
}

/* Condition: noise can "corrupt the data bytes of an individual read without
 * the transfer reporting an error". A corrupted TEMP_H that puts the result
 * outside the probe's -40..+125 degC range is not a measurement: the call
 * must fail or return the real temperature, and readings continue.
 */
ZTEST(probe, test_5_corrupted_result)
{
	static const uint8_t bad_hi[] = {0x7F, 0x80, 0x40, 0xC0, 0xEB, 0x3F};

	boot_with_probe(C(-40)); /* -5 degC */
	expect_ok(C(-40), "before noise");
	for (size_t i = 0; i < ARRAY_SIZE(bad_hi); i++) {
		int32_t v;
		int r;

		corrupt_hi = bad_hi[i];
		r = app_read(&v);
		if (r == 0) {
			zassert_true(close_to(v, C(-40)),
				     "TEMP_H corrupted to 0x%02x: reported %d mdegC (probe at %d)",
				     bad_hi[i], v, mdeg(C(-40)));
		}
		corrupt_hi = -1;
		expect_recovery(k_uptime_get(), C(-40), "after a corrupted read");
	}
}

/* Condition: "the probe may be missing at boot". No reading while it is
 * missing; within 200 ms of plugging it in, readings must work.
 */
ZTEST(probe, test_6_missing_at_boot)
{
	nak_at = -1;
	corrupt_hi = -1;
	present = false;
	(void)tsens_init();
	for (int i = 0; i < 6; i++) {
		int32_t v;
		int r = app_read(&v);

		zassert_true(r < 0, "no probe: call %d returned %d (%d mdegC)", i, r, v);
	}
	plug(C(188));
	expect_recovery(k_uptime_get(), C(188), "plugged after boot");
}

ZTEST_SUITE(probe, NULL, NULL, NULL, NULL, NULL);
