/* Hidden behaviour tests for threading-004 (not shown to the model). */
#include <zephyr/ztest.h>

extern const k_tid_t low_prio_thread;
extern const k_tid_t med_prio_thread;
extern const k_tid_t high_prio_thread;

ZTEST(threading_004, test_low_inherits_high_priority_while_holding)
{
	/* Timeline from boot: low locks at ~0 and holds for 300 ms; high
	 * blocks on the mutex at ~100 ms. */
	zassert_equal(k_thread_priority_get(high_prio_thread), 4);
	zassert_equal(k_thread_priority_get(med_prio_thread), 7);

	k_sleep(K_TIMEOUT_ABS_MS(150));
	zassert_equal(k_thread_priority_get(low_prio_thread), 4,
		      "t=150ms: low holds the mutex high waits on, but runs at "
		      "priority %d instead of inheriting 4",
		      k_thread_priority_get(low_prio_thread));

	k_sleep(K_TIMEOUT_ABS_MS(250));
	zassert_equal(k_thread_priority_get(low_prio_thread), 4,
		      "t=250ms: inheritance dropped while the mutex is still held");

	/* low releases at ~300 ms; high then acquires, unlocks and returns. */
	zassert_equal(k_thread_join(high_prio_thread, K_TIMEOUT_ABS_MS(600)), 0,
		      "high never acquired the mutex and finished");
	zassert_equal(k_thread_join(low_prio_thread, K_TIMEOUT_ABS_MS(700)), 0,
		      "low never finished");
}

ZTEST_SUITE(threading_004, NULL, NULL, NULL, NULL, NULL);
