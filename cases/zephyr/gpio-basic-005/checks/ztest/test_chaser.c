/* Hidden behaviour tests for gpio-basic-005 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/gpio/gpio_emul.h>
#include "embedeval_harness.h"

static const struct gpio_dt_spec leds[] = {
	GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios),
	GPIO_DT_SPEC_GET(DT_ALIAS(led1), gpios),
	GPIO_DT_SPEC_GET(DT_ALIAS(led2), gpios),
	GPIO_DT_SPEC_GET(DT_ALIAS(led3), gpios),
};

#define SAMPLE_MS 5
#define RUN_MS    2600

/* Which LED is on (-1 none); fails the test if more than one is. */
static int lit(void)
{
	int on = -1;

	for (int i = 0; i < ARRAY_SIZE(leds); i++) {
		if (gpio_emul_output_get(leds[i].port, leds[i].pin) == 1) {
			zassert_equal(on, -1, "LEDs %d and %d are on together", on, i);
			on = i;
		}
	}
	return on;
}

ZTEST(gpio_basic_005, test_one_led_at_a_time_in_order)
{
	int runs = 0, run_led = -1;
	int64_t run_start = 0;

	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_msleep(1); /* let main() configure the pins */

	for (int t = 0; t < RUN_MS; t += SAMPLE_MS) {
		int cur = lit();

		if (cur >= 0 && cur != run_led) {
			int64_t now = k_uptime_get();

			if (run_led >= 0) {
				zassert_equal(cur, (run_led + 1) % 4,
					      "LED %d followed LED %d", cur, run_led);
				if (runs > 1) {
					int64_t held = now - run_start;

					zassert_true(held >= 170 && held <= 240,
						     "LED %d stayed on %lld ms, not 200",
						     run_led, held);
				}
			}
			run_led = cur;
			run_start = now;
			runs++;
		}
		k_msleep(SAMPLE_MS);
	}
	/* 2.6 s at 200 ms per LED: at least two full rounds */
	zassert_true(runs >= 10, "only %d LED changes in %d ms", runs, RUN_MS);
}

ZTEST_SUITE(gpio_basic_005, NULL, NULL, NULL, NULL, NULL);
