/* Hidden behaviour tests for timer-003 (not shown to the model). */
#include <zephyr/ztest.h>
#include "embedeval_harness.h"

#define MAX_ALARMS 8

static int64_t stamps[MAX_ALARMS];
static atomic_t n_alarms;

/* The hook the prompt tells the alarm callback to call. */
void alarm_fired(void)
{
	atomic_val_t i = atomic_inc(&n_alarms);

	if (i < MAX_ALARMS) {
		stamps[i] = k_uptime_get();
	}
}

ZTEST(timer_003, test_single_alarm_after_1s)
{
	int64_t t0 = k_uptime_get();

	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_sleep(K_MSEC(900));
	zassert_equal(atomic_get(&n_alarms), 0, "alarm fired before 1 s");
	k_sleep(K_MSEC(1800));
	zassert_equal(atomic_get(&n_alarms), 1, "alarm fired %d times, expected once",
		      (int)atomic_get(&n_alarms));
	zassert_true(stamps[0] - t0 >= 990 && stamps[0] - t0 <= 1100,
		     "alarm at +%lld ms, expected ~1000", stamps[0] - t0);
}

ZTEST_SUITE(timer_003, NULL, NULL, NULL, NULL, NULL);
