/* Hidden behaviour tests for threading-005 (not shown to the model). */
#include <zephyr/ztest.h>
#include "embedeval_harness.h"

#define MAX_TICKS 32

static int64_t stamps[MAX_TICKS];
static k_tid_t runner[MAX_TICKS];
static int prio[MAX_TICKS];
static atomic_t n_ticks;

/* The hook the prompt tells the work handler to call per execution. */
void work_tick(void)
{
	atomic_val_t i = atomic_inc(&n_ticks);

	if (i < MAX_TICKS) {
		stamps[i] = k_uptime_get();
		runner[i] = k_current_get();
		prio[i] = k_thread_priority_get(k_current_get());
	}
}

ZTEST(threading_005, test_delayed_work_on_custom_queue)
{
	/* main() starts the queue and schedules the first run at +100 ms;
	 * the handler then reschedules itself every 500 ms. */
	int64_t t0 = k_uptime_get();

	embedeval_start_app_main(K_PRIO_PREEMPT(1));
	k_sleep(K_MSEC(1350));
	int n = (int)atomic_get(&n_ticks);

	zassert_equal(n, 3, "%d executions in 1350 ms, expected 3 (100, 600, 1100 ms)", n);
	zassert_true(stamps[0] - t0 >= 90 && stamps[0] - t0 <= 160,
		     "first run at +%lld ms, expected ~100", stamps[0] - t0);
	for (int i = 1; i < n; i++) {
		int64_t gap = stamps[i] - stamps[i - 1];

		zassert_true(gap >= 480 && gap <= 540, "run %d came %lld ms after the previous",
			     i, gap);
	}
	for (int i = 0; i < n; i++) {
		zassert_not_equal(runner[i], k_work_queue_thread_get(&k_sys_work_q),
				  "run %d executed on the system work queue", i);
		zassert_equal(prio[i], 5, "run %d executed at priority %d, expected the "
			      "custom queue's 5", i, prio[i]);
		zassert_equal(runner[i], runner[0], "runs executed on different threads");
	}
}

ZTEST_SUITE(threading_005, NULL, NULL, NULL, NULL, NULL);
