/* Hidden behaviour tests for timer-002 (not shown to the model). */
#include <zephyr/ztest.h>
#include "embedeval_harness.h"

#define MAX_RUNS 8

static int64_t stamps[MAX_RUNS];
static k_tid_t runner[MAX_RUNS];
static bool in_isr[MAX_RUNS];
static atomic_t n_runs;

/* The hook the prompt tells the worker to call. */
void work_executed(void)
{
	atomic_val_t i = atomic_inc(&n_runs);

	if (i < MAX_RUNS) {
		stamps[i] = k_uptime_get();
		runner[i] = k_current_get();
		in_isr[i] = k_is_in_isr();
	}
}

ZTEST(timer_002, test_one_shot_after_1s_on_system_work_queue)
{
	int64_t t0 = k_uptime_get();

	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_sleep(K_MSEC(900));
	zassert_equal(atomic_get(&n_runs), 0, "work ran before the 1 s timer expired");
	k_sleep(K_MSEC(1800)); /* t0 + 2.7 s: a periodic timer would have fired again */
	zassert_equal(atomic_get(&n_runs), 1, "work ran %d times, expected once",
		      (int)atomic_get(&n_runs));
	zassert_true(stamps[0] - t0 >= 990 && stamps[0] - t0 <= 1100,
		     "work ran at +%lld ms, expected ~1000", stamps[0] - t0);
	zassert_false(in_isr[0], "worker ran in the timer ISR, not on a work queue");
	zassert_equal(runner[0], k_work_queue_thread_get(&k_sys_work_q),
		      "worker did not run on the system work queue");
}

ZTEST_SUITE(timer_002, NULL, NULL, NULL, NULL, NULL);
