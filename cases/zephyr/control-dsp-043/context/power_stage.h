/*
 * power_stage.h - coil driver power stage: current sense ADC and H-bridge.
 *
 * FULL SCALES (Q15 1.0 corresponds to)
 *   coil current   PS_CURRENT_FS_MA  (signed: current can flow both ways)
 *   bridge voltage PS_VOLTAGE_FS_MV  (signed)
 *
 * The H-bridge cannot produce its full scale: the high-side bootstrap
 * capacitors need headroom, so the output command must stay within
 * +/-PS_V_LIMIT_Q15 (22.0 V). A larger command is a bug in the caller: the
 * driver clamps it and counts it in ps_misuse_count().
 *
 * CONTEXT
 *   ps_read_current() and ps_set_voltage() belong to the control interrupt
 *   (the PWM period interrupt, every PS_CTRL_PERIOD_US): the ADC sample is
 *   latched for it. Calls from any other context are counted as misuse.
 */
#ifndef POWER_STAGE_H
#define POWER_STAGE_H

#include "qmath.h"

#define PS_CURRENT_FS_MA  10000
#define PS_VOLTAGE_FS_MV  24000
#define PS_V_LIMIT_Q15    ((q15_t)30037) /* 22.0 V of 24.0 V */
#define PS_CTRL_PERIOD_US 50             /* 20 kHz */

/* Coil current of this period, Q15 of PS_CURRENT_FS_MA. */
q15_t ps_read_current(void);

/* Bridge output voltage command, Q15 of PS_VOLTAGE_FS_MV. */
void ps_set_voltage(q15_t v);

unsigned int ps_misuse_count(void);

/* Board-level hardware access, used by power_stage.c only. */
q15_t bsp_adc_current_sample(void);
void bsp_bridge_write(q15_t v);

#endif /* POWER_STAGE_H */
