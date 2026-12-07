/* Hidden behaviour tests for timer-005 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include "embedeval_harness.h"

extern atomic_t fast_count;
extern atomic_t mid_count;
extern atomic_t slow_count;

static void expect_count(const char *name, long got, int64_t elapsed_ms, int period_ms)
{
	long want = (long)(elapsed_ms / period_ms);

	/* the expiry that coincides with main()'s return may land either side */
	zassert_true(got >= want - 1 && got <= want,
		     "%s=%ld after %lld ms, want about %ld (%d ms period)", name, got,
		     elapsed_ms, want, period_ms);
}

ZTEST(timer_005, test_counts_match_periods)
{
	int ret = -1;
	int64_t start = k_uptime_get();

	zassert_ok(embedeval_run_app_main(K_SECONDS(20), &ret),
		   "main() did not return after its 5 rounds");
	int64_t elapsed = k_uptime_get() - start;
	long fast = atomic_get(&fast_count);
	long mid = atomic_get(&mid_count);
	long slow = atomic_get(&slow_count);

	zassert_equal(ret, 0, "main() returned %d", ret);
	zassert_true(elapsed >= 7900, "main() returned after only %lld ms", elapsed);
	expect_count("fast_count", fast, elapsed, 100);
	expect_count("mid_count", mid, elapsed, 250);
	expect_count("slow_count", slow, elapsed, 1000);
}

ZTEST_SUITE(timer_005, NULL, NULL, NULL, NULL, NULL);
