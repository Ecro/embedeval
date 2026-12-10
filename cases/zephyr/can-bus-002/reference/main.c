/*
 * VEHICLE_STATUS (DBC id 416 = 0x1A0) signal packing / unpacking.
 *
 * DBC bit numbering: bit n is bit (n % 8) of data[n / 8].
 * Intel (@1): start bit is the LSB, the signal grows towards higher bits.
 * Motorola (@0): start bit is the MSB; inside a byte the signal runs from
 * bit 7 down to bit 0, then continues at bit 7 of the next byte.
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/can.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#define VEHICLE_STATUS_ID 0x1A0U

struct vehicle_status {
	double engine_speed;  /* EngineSpeed, rpm */
	double coolant_temp;  /* CoolantTemp, degC */
	double torque;        /* Torque, Nm */
	double gear;          /* Gear */
	double alive_counter; /* AliveCounter */
	double lat_accel;     /* LatAccel, m/s2 */
	double wheel_speed;   /* WheelSpeed, km/h */
};

struct signal_def {
	uint8_t start;
	uint8_t length;
	bool motorola;
	bool is_signed;
	double factor;
	double offset;
	double min;
	double max;
	size_t field;
};

#define FIELD(f) offsetof(struct vehicle_status, f)

static const struct signal_def signals[] = {
	{7, 16, true, false, 0.25, 0.0, 0.0, 16383.75, FIELD(engine_speed)},
	{16, 8, false, false, 1.0, -40.0, -40.0, 215.0, FIELD(coolant_temp)},
	{27, 12, true, true, 0.5, 0.0, -1024.0, 1023.5, FIELD(torque)},
	{28, 4, false, false, 1.0, 0.0, 0.0, 8.0, FIELD(gear)},
	{40, 4, false, false, 1.0, 0.0, 0.0, 15.0, FIELD(alive_counter)},
	{44, 10, false, true, 0.02, 0.0, -10.24, 10.22, FIELD(lat_accel)},
	{54, 10, false, false, 0.5, 0.0, 0.0, 500.0, FIELD(wheel_speed)},
};

/* Position of the k-th bit counted from the LSB (k = 0) of a signal. */
static unsigned int bit_position(const struct signal_def *s, unsigned int k)
{
	if (!s->motorola) {
		return s->start + k;
	}

	/* walk from the MSB (start bit) towards the LSB */
	unsigned int pos = s->start;

	for (unsigned int i = s->length - 1U; i > k; i--) {
		if ((pos % 8U) == 0U) {
			pos += 15U; /* bit 0 of byte n -> bit 7 of byte n + 1 */
		} else {
			pos--;
		}
	}
	return pos;
}

static void put_raw(uint8_t data[8], const struct signal_def *s, uint64_t raw)
{
	for (unsigned int k = 0; k < s->length; k++) {
		unsigned int pos = bit_position(s, k);
		uint8_t mask = (uint8_t)(1U << (pos % 8U));

		if ((raw >> k) & 1U) {
			data[pos / 8U] |= mask;
		} else {
			data[pos / 8U] &= (uint8_t)~mask;
		}
	}
}

static uint64_t get_raw(const uint8_t data[8], const struct signal_def *s)
{
	uint64_t raw = 0;

	for (unsigned int k = 0; k < s->length; k++) {
		unsigned int pos = bit_position(s, k);

		if ((data[pos / 8U] >> (pos % 8U)) & 1U) {
			raw |= (uint64_t)1U << k;
		}
	}
	return raw;
}

int vehicle_status_pack(const struct vehicle_status *msg, uint8_t data[8])
{
	int clamped = 0;

	memset(data, 0, 8);

	for (size_t i = 0; i < ARRAY_SIZE(signals); i++) {
		const struct signal_def *s = &signals[i];
		double phys = *(const double *)((const uint8_t *)msg + s->field);

		if (phys > s->max) {
			phys = s->max;
			clamped++;
		} else if (phys < s->min) {
			phys = s->min;
			clamped++;
		}

		/* round() rounds halfway cases away from zero */
		int64_t raw = (int64_t)round((phys - s->offset) / s->factor);
		uint64_t mask = (s->length == 64U) ? UINT64_MAX : ((1ULL << s->length) - 1U);

		put_raw(data, s, (uint64_t)raw & mask);
	}

	return clamped;
}

void vehicle_status_unpack(const uint8_t data[8], struct vehicle_status *msg)
{
	for (size_t i = 0; i < ARRAY_SIZE(signals); i++) {
		const struct signal_def *s = &signals[i];
		uint64_t raw = get_raw(data, s);
		int64_t value;

		if (s->is_signed && ((raw >> (s->length - 1U)) & 1U)) {
			value = (int64_t)(raw | ~((1ULL << s->length) - 1U));
		} else {
			value = (int64_t)raw;
		}

		*(double *)((uint8_t *)msg + s->field) = (double)value * s->factor + s->offset;
	}
}

int vehicle_status_send(const struct device *can, const struct vehicle_status *msg)
{
	struct can_frame frame = {
		.id = VEHICLE_STATUS_ID,
		.flags = 0U,
		.dlc = 8U,
	};

	(void)vehicle_status_pack(msg, frame.data);

	/* NULL callback: blocks until the frame has been sent */
	return can_send(can, &frame, K_MSEC(100), NULL, NULL);
}
