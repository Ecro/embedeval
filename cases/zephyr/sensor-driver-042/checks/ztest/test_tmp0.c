/* Hidden behaviour tests for sensor-driver-042 (not shown to the model).
 *
 * The suite is the board code: i2c1_transfer() simulates the I2C1 wire with
 * TMP0 (the prompt's datasheet) at 0x48 and the config EEPROM at 0x50, and
 * board_tmp0_drdy_attach() stores the handler, which the suite calls from
 * real interrupt context (irq_offload) when a conversion completes. A second
 * driver thread uses the bus the whole time. The project's bus.c and
 * envlog.c count breaches of their documented rules.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/irq_offload.h>
#include <string.h>

#include "../src/board.h"
#include "../src/bus.h"
#include "../src/envlog.h"

int tmp0_init(void);
uint32_t tmp0_error_count(void);

#define EEPROM_ADDR 0x50
#define BYTE_US     25 /* ~400 kHz */

/* ---- TMP0 model ---- */
static struct {
	uint8_t reg[256];
	uint8_t ptr;
	void (*handler)(void *);
	void *arg;
	int nack_next;
	int bad;
	char first_bad[96];
} tmp;

static volatile unsigned int other_starved, other_xfers;

static void tmp_violation(const char *what)
{
	if (tmp.bad++ == 0) {
		strncpy(tmp.first_bad, what, sizeof(tmp.first_bad) - 1);
	}
}

int board_tmp0_drdy_attach(void (*handler)(void *arg), void *arg)
{
	tmp.handler = handler;
	tmp.arg = arg;
	return 0;
}

static void set_temp(uint16_t raw)
{
	tmp.reg[0x01] = raw & 0xFF;
	tmp.reg[0x02] = raw >> 8;
}

int i2c1_transfer(uint8_t addr, const uint8_t *wbuf, size_t wlen, uint8_t *rbuf, size_t rlen)
{
	k_busy_wait(BYTE_US * (1 + wlen + rlen));
	if (addr == EEPROM_ADDR) {
		if (rbuf) {
			memset(rbuf, 0xFF, rlen);
		}
		return 0;
	}
	if (addr != BOARD_TMP0_I2C_ADDR) {
		return -EIO;
	}
	if (tmp.nack_next > 0) {
		tmp.nack_next--;
		return -EIO;
	}
	if (wlen > 0) {
		tmp.ptr = wbuf[0];
		for (size_t i = 1; i < wlen; i++, tmp.ptr++) {
			if (tmp.ptr != 0x10) {
				tmp_violation("write to a read-only TMP0 register");
				continue;
			}
			/* datasheet: CTRL bits 7:4 reserved, write 0 */
			if (wbuf[i] & 0xF0) {
				tmp_violation("CTRL reserved bits written as 1");
			}
			tmp.reg[0x10] = wbuf[i];
		}
	}
	bool got_l = false, got_h = false;

	for (size_t i = 0; i < rlen; i++, tmp.ptr++) {
		rbuf[i] = tmp.reg[tmp.ptr];
		got_l |= tmp.ptr == 0x01;
		if (tmp.ptr == 0x02) {
			got_h = true;
			tmp.reg[0x00] &= ~BIT(0);
		}
	}
	/* datasheet: a conversion can complete between two transactions; make it
	 * happen whenever a transaction read only one half of the temperature.
	 */
	if (got_l != got_h) {
		uint16_t raw = tmp.reg[0x01] | tmp.reg[0x02] << 8;

		set_temp(raw ^ 0x2A5A);
	}
	return 0;
}

static void drdy_isr(const void *arg)
{
	ARG_UNUSED(arg);
	if (tmp.handler) {
		tmp.handler(tmp.arg);
	}
}

/* A conversion completes: new value, DRDY set, rising edge on the pin. */
static void conversion(int16_t raw)
{
	set_temp((uint16_t)raw);
	tmp.reg[0x00] |= BIT(0);
	/* DRDY pin only driven with EN and DRDY_EN set */
	if ((tmp.reg[0x10] & 0x09) == 0x09) {
		irq_offload(drdy_isr, NULL);
	}
}

/* ---- another driver on I2C1 (EEPROM), well behaved ---- */
static void other_driver(void *a, void *b, void *c)
{
	uint8_t ptr = 0, buf[8];

	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	for (;;) {
		k_msleep(3);
		if (bus_acquire(K_MSEC(10)) != 0) {
			other_starved++;
			continue;
		}
		(void)bus_write_read(EEPROM_ADDR, &ptr, 1, buf, sizeof(buf));
		bus_release();
		other_xfers++;
	}
}

K_THREAD_DEFINE(other_drv, 1024, other_driver, NULL, NULL, NULL, 4, 0, 50);

#define assert_rules_kept()                                                                \
	do {                                                                               \
		zassert_equal(bus_misuse_count(), 0, "bus rule broken: %s",                \
			      bus_misuse_last());                                          \
		zassert_equal(envlog_misuse_count(), 0,                                    \
			      "envlog_put() from an ISR or with the bus held");            \
		zassert_equal(tmp.bad, 0, "TMP0 datasheet violation: %s", tmp.first_bad); \
		zassert_equal(other_starved, 0, "another driver could not get the bus");  \
	} while (0)

static int init_ret = -1;

static void *setup(void)
{
	tmp.reg[0x0F] = 0xA7;
	init_ret = tmp0_init();
	return NULL;
}

static void before(void *f)
{
	ARG_UNUSED(f);
	k_msleep(30);
}

/* Run n conversions 20 ms apart (50 Hz) and check what was logged. */
static void run_conversions(const int16_t *raw, int n, int skip_idx)
{
	int64_t t_pulse[64];

	envlog_clear();
	for (int i = 0; i < n; i++) {
		if (i == skip_idx) {
			tmp.nack_next = 1;
		}
		t_pulse[i] = k_uptime_get();
		conversion(raw[i]);
		k_msleep(20);
	}
	k_msleep(30);

	int want = skip_idx >= 0 ? n - 1 : n;

	zassert_equal(envlog_count(), want, "%u samples logged for %d conversions, want %d",
		      envlog_count(), n, want);
	for (int i = 0, j = 0; i < n; i++) {
		struct env_sample s;

		if (i == skip_idx) {
			continue;
		}
		zassert_equal(envlog_get(j++, &s), 0, NULL);
		/* envlog.h units: milli-degrees Celsius; datasheet: 1/128 degC per LSB;
		 * prompt: any rounding
		 */
		int32_t exact_x128 = (int32_t)raw[i] * 1000;
		int32_t lo = exact_x128 / 128 - 1, hi = exact_x128 / 128 + 1;

		zassert_true(s.value >= lo && s.value <= hi,
			     "conversion %d: raw %d logged as %d, want %d m degC (+-1)", i, raw[i],
			     s.value, exact_x128 / 128);
		/* prompt: quantity temperature, sensor ENV_SENSOR_TMP0 */
		zassert_equal(s.quantity, ENV_Q_TEMPERATURE, "quantity %u", s.quantity);
		zassert_equal(s.sensor, ENV_SENSOR_TMP0, "sensor id %u", s.sensor);
		/* envlog.h: t_ms is k_uptime_get() at the time of the measurement */
		zassert_true(s.t_ms >= t_pulse[i] && s.t_ms <= t_pulse[i] + 15,
			     "conversion %d at %lld ms logged with t_ms %lld", i, t_pulse[i],
			     s.t_ms);
	}
}

/* Prompt: WHO_AM_I checked, continuous 50 Hz with DRDY pin, returns 0. */
ZTEST(tmp0, test_init_configures_sensor)
{
	zassert_equal(init_ret, 0, "tmp0_init returned %d", init_ret);
	zassert_equal(tmp.reg[0x10], 0x0D, "CTRL = 0x%02x, want 0x0D (EN, ODR 50 Hz, DRDY_EN)",
		      tmp.reg[0x10]);
	zassert_not_null(tmp.handler, "no DRDY handler installed");
	assert_rules_kept();
}

/* Prompt: one sample per conversion, project units (m degC), sign of the
 * two's-complement value, both halves from the same conversion; bus and
 * envlog rules (no bus access from the DRDY interrupt, no logging with the
 * bus held).
 */
ZTEST(tmp0, test_values_units_and_sign)
{
	static const int16_t raw[] = {3008, -1312, 1, -1, 0, 32767, -32768, 12345, -200};
	uint32_t err0 = tmp0_error_count();

	run_conversions(raw, ARRAY_SIZE(raw), -1);
	assert_rules_kept();
	zassert_equal(tmp0_error_count(), err0, "errors counted without a failure");
}

/* Prompt: keep up with 50 Hz while the other drivers use the bus. */
ZTEST(tmp0, test_keeps_up_at_50hz_on_a_shared_bus)
{
	static int16_t raw[60];
	unsigned int xfers0 = other_xfers;

	for (int i = 0; i < 60; i++) {
		raw[i] = (int16_t)(2000 + 37 * i - (i & 1) * 4000);
	}
	run_conversions(raw, ARRAY_SIZE(raw), -1);
	assert_rules_kept();
	zassert_true(other_xfers - xfers0 > 100, "other driver made only %u transfers",
		     other_xfers - xfers0);
}

/* Prompt: a failed read is not retried, is counted, logs nothing, and the
 * driver carries on. bus.h: the bus is released on error paths too.
 */
ZTEST(tmp0, test_failed_read_counted_and_skipped)
{
	static const int16_t raw[] = {100, 200, 300, 400, 500, 600};
	uint32_t err0 = tmp0_error_count();

	run_conversions(raw, ARRAY_SIZE(raw), 2);
	assert_rules_kept();
	zassert_equal(tmp0_error_count() - err0, 1, "%u failures counted, want 1",
		      tmp0_error_count() - err0);
	/* a later conversion still works and the bus is free for others */
	run_conversions(raw, 2, -1);
	assert_rules_kept();
}

ZTEST_SUITE(tmp0, NULL, setup, before, NULL, NULL);
