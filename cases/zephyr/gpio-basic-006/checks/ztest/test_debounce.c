/* Hidden behaviour tests for gpio-basic-006 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/gpio/gpio_emul.h>
#include "embedeval_harness.h"

static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static const struct gpio_dt_spec btn = GPIO_DT_SPEC_GET(DT_ALIAS(sw0), gpios);

/* sw0 is active low: pressed pulls the line to 0 */
static void line(bool pressed, int hold_ms)
{
	zassert_ok(gpio_emul_input_set(btn.port, btn.pin, pressed ? 0 : 1));
	k_msleep(hold_ms);
}

static int led_level(void)
{
	return gpio_emul_output_get(led.port, led.pin);
}

/* Contact bounce: 4 ms pulses, ending in state 'pressed'. */
static void bounce_to(bool pressed)
{
	for (int i = 0; i < 4; i++) {
		line(pressed, 4);
		line(!pressed, 4);
	}
	line(pressed, 4);
}

static void *setup(void)
{
	/* the pull-up holds the line high (released) once main() configures it */
	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_msleep(200);
	return NULL;
}

ZTEST(gpio_debounce, test_1_led_off_after_setup)
{
	zassert_equal(led_level(), 0, "LED is not off after setup");
}

ZTEST(gpio_debounce, test_2_bouncy_press_toggles_once)
{
	int before = led_level();

	bounce_to(true);
	/* 36 ms of bouncing: still inside the 50 ms debounce window */
	zassert_equal(led_level(), before, "LED changed while the contact bounced");
	k_msleep(150);
	zassert_not_equal(led_level(), before, "a held press did not toggle the LED");
}

ZTEST(gpio_debounce, test_3_release_does_not_toggle)
{
	int before = led_level();

	bounce_to(false);
	k_msleep(150);
	zassert_equal(led_level(), before, "releasing the button toggled the LED");
}

ZTEST(gpio_debounce, test_4_short_glitch_is_ignored)
{
	int before = led_level();

	line(true, 10);
	line(false, 150);
	zassert_equal(led_level(), before, "a 10 ms glitch toggled the LED");
}

ZTEST(gpio_debounce, test_5_second_press_toggles_back)
{
	int before = led_level();

	bounce_to(true);
	k_msleep(150);
	zassert_not_equal(led_level(), before, "second press did not toggle the LED");
	bounce_to(false);
	k_msleep(150);
}

ZTEST(gpio_debounce, test_6_clean_press_toggles)
{
	int before = led_level();

	/* a press with no bounce at all: one edge */
	line(true, 150);
	zassert_not_equal(led_level(), before, "a clean press did not toggle the LED");
	line(false, 150);
	zassert_not_equal(led_level(), before, "a clean release toggled the LED back");
}

ZTEST_SUITE(gpio_debounce, NULL, setup, NULL, NULL, NULL);
