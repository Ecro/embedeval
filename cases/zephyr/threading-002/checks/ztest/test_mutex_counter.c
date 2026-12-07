/* Hidden behaviour tests for threading-002 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stdint.h>

extern uint32_t shared_counter;
extern struct k_mutex counter_mutex;

ZTEST(threading_002, test_ten_interleaved_increments_and_mutex_released)
{
	/* Threads start at boot and sleep 50 ms between iterations, so after
	 * ~60 ms each has incremented once or twice: neither ran all 5
	 * iterations back to back. */
	k_sleep(K_TIMEOUT_ABS_MS(60));
	uint32_t early = shared_counter;

	zassert_true(early >= 2 && early <= 4,
		     "after 60 ms counter is %u (expected 2-4)", early);

	/* 5 iterations x 50 ms: both threads are done well before 1 s. */
	k_sleep(K_TIMEOUT_ABS_MS(1000));
	zassert_equal(shared_counter, 10, "counter is %u, expected 10", shared_counter);
	zassert_equal(k_mutex_lock(&counter_mutex, K_NO_WAIT), 0,
		      "counter_mutex is still held after both threads finished");
	k_mutex_unlock(&counter_mutex);
}

ZTEST_SUITE(threading_002, NULL, NULL, NULL, NULL, NULL);
