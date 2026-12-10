/*
 * envlog.h - the environmental data log (flash-backed ring of samples).
 *
 * Every sensor driver reports its measurements here, one envlog_put() per
 * measurement.
 *
 * UNITS (project-wide, fixed per quantity; never scale in the log reader)
 *   ENV_Q_TEMPERATURE   milli-degrees Celsius   (23.5 C  -> 23500)
 *   ENV_Q_HUMIDITY      milli-percent RH        (41.2 %  -> 41200)
 *   ENV_Q_PRESSURE      pascal                  (1013.25 hPa -> 101325)
 *
 * TIMESTAMPS
 *   t_ms is k_uptime_get() at the time of the measurement.
 *
 * CONTEXT
 *   envlog_put() writes to flash and blocks for a few milliseconds. Thread
 *   context only, and never while holding a shared bus (see bus.h: that
 *   would stall every other driver on the bus for the whole flash write).
 *   Both are detected and counted by envlog_misuse_count(); the sample is
 *   still stored.
 */
#ifndef ENVLOG_H
#define ENVLOG_H

#include <stdint.h>

enum env_quantity {
	ENV_Q_TEMPERATURE = 1,
	ENV_Q_HUMIDITY = 2,
	ENV_Q_PRESSURE = 3,
};

struct env_sample {
	int64_t t_ms;
	int32_t value;    /* in the unit of the quantity, see above */
	uint8_t quantity; /* enum env_quantity */
	uint8_t sensor;   /* driver's sensor id (ENV_SENSOR_*) */
};

#define ENV_SENSOR_HUM0  1
#define ENV_SENSOR_PRS0  2
#define ENV_SENSOR_TMP0  3

/* Append one sample. 0, or -ENOSPC when the log is full. */
int envlog_put(const struct env_sample *s);

/* Read back (diagnostics/tests). */
unsigned int envlog_count(void);
int envlog_get(unsigned int idx, struct env_sample *out);
void envlog_clear(void);
unsigned int envlog_misuse_count(void);

#endif /* ENVLOG_H */
