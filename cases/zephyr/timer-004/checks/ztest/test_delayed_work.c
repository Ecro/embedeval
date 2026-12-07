/* Hidden behaviour tests for timer-004 (not shown to the model). */
#include <zephyr/ztest.h>
#include "embedeval_harness.h"

#define MAX_RUNS 8

static int64_t stamps[MAX_RUNS];
static k_tid_t runner[MAX_RUNS];
static atomic_t n_runs;

/* The hook the prompt tells the worker to call. */
void delayed_work_ran(void)
{
	atomic_val_t i = atomic_inc(&n_runs);

	if (i < MAX_RUNS) {
		stamps[i] = k_uptime_get();
		runner[i] = k_current_get();
	}
}

ZTEST(timer_004, test_runs_once_after_500ms)
{
	int64_t t0 = k_uptime_get();

	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_sleep(K_MSEC(450));
	zassert_equal(atomic_get(&n_runs), 0, "work ran before 500 ms");
	k_sleep(K_MSEC(1200));
	zassert_equal(atomic_get(&n_runs), 1, "work ran %d times, expected once",
		      (int)atomic_get(&n_runs));
	zassert_true(stamps[0] - t0 >= 495 && stamps[0] - t0 <= 560,
		     "work ran at +%lld ms, expected ~500", stamps[0] - t0);
	zassert_equal(runner[0], k_work_queue_thread_get(&k_sys_work_q),
		      "work did not run on the system work queue");
}

ZTEST_SUITE(timer_004, NULL, NULL, NULL, NULL, NULL);
