/* Hidden behaviour tests for gpio-basic-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/gpio/gpio_emul.h>
#include "embedeval_harness.h"

static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static const struct gpio_dt_spec btn = GPIO_DT_SPEC_GET(DT_ALIAS(sw0), gpios);

/* sw0 is active low: pressed pulls the line to 0 */
static void press(bool down)
{
	zassert_ok(gpio_emul_input_set(btn.port, btn.pin, down ? 0 : 1));
	k_msleep(20);
}

static int led_level(void)
{
	return gpio_emul_output_get(led.port, led.pin);
}

ZTEST(gpio_basic_001, test_each_press_toggles_led)
{
	gpio_flags_t flags;

	/* the pull-up holds the line high (released) once main() configures it */
	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_msleep(200);

	zassert_ok(gpio_emul_flags_get(led.port, led.pin, &flags));
	zassert_true(flags & GPIO_OUTPUT, "LED pin is not an output");
	zassert_equal(led_level(), 0, "LED is not off after setup");
	zassert_ok(gpio_emul_flags_get(btn.port, btn.pin, &flags));
	zassert_true(flags & GPIO_INPUT, "button pin is not an input");

	/*
	 * Falling-edge and both-edge interrupts are both allowed, so a release
	 * may toggle again; every press must change the LED from what it was.
	 */
	for (int i = 0; i < 3; i++) {
		int before = led_level();

		press(true);
		zassert_not_equal(led_level(), before, "press %d did not toggle the LED", i + 1);
		press(false);
	}
}

ZTEST_SUITE(gpio_basic_001, NULL, NULL, NULL, NULL, NULL);
