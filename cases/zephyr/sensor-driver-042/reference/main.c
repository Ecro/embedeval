/*
 * TMP0 temperature sensor driver.
 *
 * The DRDY handler runs in interrupt context, where the bus layer may not be
 * used, so it only timestamps the conversion and wakes the driver thread.
 * The thread holds the bus just for the register read and releases it
 * before logging (envlog_put() blocks on a flash write).
 */
#include <errno.h>
#include <stdint.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/printk.h>

#include "board.h"
#include "bus.h"
#include "envlog.h"

#define TMP0_REG_TEMP_L   0x01
#define TMP0_REG_WHO_AM_I 0x0F
#define TMP0_REG_CTRL     0x10
#define TMP0_WHO_AM_I     0xA7

#define TMP0_CTRL_EN      BIT(0)
#define TMP0_CTRL_ODR_50  (2u << 1)
#define TMP0_CTRL_DRDY_EN BIT(3)

#define TMP0_STACK_SIZE 1024
#define TMP0_PRIORITY   5

/* timestamps of conversions not yet read (a few in case the bus is busy) */
K_MSGQ_DEFINE(tmp0_drdy_q, sizeof(int64_t), 4, sizeof(int64_t));
K_THREAD_STACK_DEFINE(tmp0_stack, TMP0_STACK_SIZE);
static struct k_thread tmp0_thread_data;
static atomic_t tmp0_errors;

static void tmp0_drdy_isr(void *arg)
{
	int64_t now = k_uptime_get();

	ARG_UNUSED(arg);
	(void)k_msgq_put(&tmp0_drdy_q, &now, K_NO_WAIT);
}

static int tmp0_read_reg(uint8_t reg, uint8_t *buf, size_t len)
{
	int err = bus_acquire(K_FOREVER);

	if (err != 0) {
		return err;
	}
	err = bus_write_read(BOARD_TMP0_I2C_ADDR, &reg, 1, buf, len);
	bus_release();
	return err;
}

static int tmp0_write_reg(uint8_t reg, uint8_t val)
{
	uint8_t buf[2] = {reg, val};
	int err = bus_acquire(K_FOREVER);

	if (err != 0) {
		return err;
	}
	err = bus_write(BOARD_TMP0_I2C_ADDR, buf, sizeof(buf));
	bus_release();
	return err;
}

static void tmp0_thread(void *p1, void *p2, void *p3)
{
	int64_t t_ms;
	uint8_t raw[2];

	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);

	for (;;) {
		k_msgq_get(&tmp0_drdy_q, &t_ms, K_FOREVER);

		/* TEMP_L and TEMP_H in one transaction: same conversion */
		if (tmp0_read_reg(TMP0_REG_TEMP_L, raw, sizeof(raw)) != 0) {
			atomic_inc(&tmp0_errors);
			continue;
		}

		int16_t counts = (int16_t)((uint16_t)raw[1] << 8 | raw[0]);
		struct env_sample s = {
			.t_ms = t_ms,
			/* 1/128 degC per LSB -> milli-degC */
			.value = (int32_t)counts * 1000 / 128,
			.quantity = ENV_Q_TEMPERATURE,
			.sensor = ENV_SENSOR_TMP0,
		};

		(void)envlog_put(&s);
	}
}

int tmp0_init(void)
{
	uint8_t id;
	int err = tmp0_read_reg(TMP0_REG_WHO_AM_I, &id, 1);

	if (err != 0) {
		return err;
	}
	if (id != TMP0_WHO_AM_I) {
		return -ENODEV;
	}

	k_thread_create(&tmp0_thread_data, tmp0_stack, K_THREAD_STACK_SIZEOF(tmp0_stack),
			tmp0_thread, NULL, NULL, NULL, TMP0_PRIORITY, 0, K_NO_WAIT);

	err = board_tmp0_drdy_attach(tmp0_drdy_isr, NULL);
	if (err != 0) {
		return err;
	}
	return tmp0_write_reg(TMP0_REG_CTRL,
			      TMP0_CTRL_EN | TMP0_CTRL_ODR_50 | TMP0_CTRL_DRDY_EN);
}

uint32_t tmp0_error_count(void)
{
	return (uint32_t)atomic_get(&tmp0_errors);
}

int main(void)
{
	int err = tmp0_init();

	if (err != 0) {
		printk("tmp0_init failed: %d\n", err);
		return err;
	}
	printk("TMP0 running\n");
	return 0;
}
