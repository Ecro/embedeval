/* Hidden behaviour tests for threading-008 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stdint.h>

#define MAX_REPORTS 32

static int64_t stamps[MAX_REPORTS];
static uint32_t reported[MAX_REPORTS];
static int prio[MAX_REPORTS];
static atomic_t n_reports;

/* The hook the prompt tells rt_thread() to call every iteration. */
void report_work_time(uint32_t us)
{
	atomic_val_t i = atomic_inc(&n_reports);

	if (i < MAX_REPORTS) {
		stamps[i] = k_uptime_get();
		reported[i] = us;
		prio[i] = k_thread_priority_get(k_current_get());
	}
}

ZTEST(threading_008, test_periodic_high_priority_measurement)
{
	/* The thread starts at boot and runs every ~100 ms. */
	k_sleep(K_TIMEOUT_ABS_MS(650));
	int n = (int)atomic_get(&n_reports);

	zassert_true(n >= 6 && n <= 8, "%d iterations in 650 ms, expected ~7", n);
	for (int i = 0; i < n; i++) {
		zassert_true(prio[i] < 5, "iteration %d ran at priority %d (must be < 5)", i,
			     prio[i]);
		/* do_work() takes no simulated time on native_sim: anything near
		 * the deadline means the timed window blocked or slept. */
		zassert_true(reported[i] <= 10000,
			     "iteration %d measured %u us: the timed window must not block",
			     i, reported[i]);
	}
	for (int i = 1; i < n; i++) {
		int64_t gap = stamps[i] - stamps[i - 1];

		zassert_true(gap >= 90 && gap <= 130, "iteration %d came %lld ms after the "
			     "previous", i, gap);
	}
}

ZTEST_SUITE(threading_008, NULL, NULL, NULL, NULL, NULL);
