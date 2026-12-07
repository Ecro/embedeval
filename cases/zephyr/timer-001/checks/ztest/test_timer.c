/* Hidden behaviour tests for timer-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include "embedeval_harness.h"

extern volatile int counter;

ZTEST(timer_001, test_counts_every_500ms_from_main)
{
	zassert_equal(counter, 0, "counter must start at 0 (got %d)", counter);

	/* main() starts the timer; sample between expiries (250 ms margin) */
	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_msleep(250);
	zassert_equal(counter, 0, "t=250ms: no expiry yet, got %d", counter);
	k_msleep(1000);
	zassert_equal(counter, 2, "t=1250ms: expected 2 expiries, got %d", counter);
	k_msleep(1500);
	zassert_equal(counter, 5, "t=2750ms: expected 5 expiries, got %d", counter);
}

ZTEST_SUITE(timer_001, NULL, NULL, NULL, NULL, NULL);
