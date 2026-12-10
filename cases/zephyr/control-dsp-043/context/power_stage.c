/* power_stage.c - coil driver power stage. See power_stage.h. */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include "power_stage.h"

static unsigned int misuse_count;

static void misuse(const char *what)
{
	if (misuse_count++ < 4) {
		printk("power_stage: MISUSE: %s\n", what);
	}
}

q15_t ps_read_current(void)
{
	if (!k_is_in_isr()) {
		misuse("ps_read_current() outside the control interrupt");
	}
	return bsp_adc_current_sample();
}

void ps_set_voltage(q15_t v)
{
	if (!k_is_in_isr()) {
		misuse("ps_set_voltage() outside the control interrupt");
	}
	if (v > PS_V_LIMIT_Q15 || v < -PS_V_LIMIT_Q15) {
		misuse("bridge command beyond PS_V_LIMIT_Q15");
		v = v > 0 ? PS_V_LIMIT_Q15 : -PS_V_LIMIT_Q15;
	}
	bsp_bridge_write(v);
}

unsigned int ps_misuse_count(void)
{
	return misuse_count;
}
