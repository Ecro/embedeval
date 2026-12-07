/* Hidden behaviour tests for adc-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/adc.h>
#include <zephyr/drivers/adc/adc_emul.h>
#include "embedeval_harness.h"

extern int32_t latest_mv;

static const struct adc_dt_spec chan = ADC_DT_SPEC_GET(DT_PATH(zephyr_user));

static void expect_mv(int32_t want)
{
	int32_t got = latest_mv;

	zassert_true(got >= want - 2 && got <= want + 2, "latest_mv=%d, input was %d mV", got,
		     want);
}

ZTEST(adc_001, test_millivolts_follow_input)
{
	zassert_ok(adc_emul_const_value_set(chan.dev, chan.channel_id, 1650));
	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_msleep(500);
	expect_mv(1650);

	/* the loop keeps sampling: a new input shows up within a period */
	zassert_ok(adc_emul_const_value_set(chan.dev, chan.channel_id, 420));
	k_msleep(1100);
	expect_mv(420);

	zassert_ok(adc_emul_const_value_set(chan.dev, chan.channel_id, 3000));
	k_msleep(1100);
	expect_mv(3000);
}

ZTEST_SUITE(adc_001, NULL, NULL, NULL, NULL, NULL);
