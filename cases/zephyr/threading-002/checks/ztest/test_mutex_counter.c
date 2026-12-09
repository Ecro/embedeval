/* Hidden behaviour tests for threading-002 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stdint.h>
#include "embedeval_harness.h"

extern uint32_t shared_counter;
extern struct k_mutex counter_mutex;

/* main() runs in its own thread; record the counter the moment it returns. */
K_THREAD_STACK_DEFINE(main_runner_stack, EMBEDEVAL_APP_MAIN_STACK);
static struct k_thread main_runner;
static volatile int main_ret = -1;
static volatile uint32_t counter_at_main_return = UINT32_MAX;

static void main_runner_entry(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	main_ret = embedeval_app_main();
	counter_at_main_return = shared_counter;
}

ZTEST(threading_002, test_ten_interleaved_increments_and_mutex_released)
{
	k_tid_t runner = k_thread_create(&main_runner, main_runner_stack,
					 K_THREAD_STACK_SIZEOF(main_runner_stack),
					 main_runner_entry, NULL, NULL, NULL,
					 K_PRIO_PREEMPT(7), 0, K_NO_WAIT);

	/* Threads start at boot and sleep 50 ms between iterations, so after
	 * ~60 ms each has incremented once or twice: neither ran all 5
	 * iterations back to back. */
	k_sleep(K_TIMEOUT_ABS_MS(60));
	uint32_t early = shared_counter;

	zassert_true(early >= 2 && early <= 4,
		     "after 60 ms counter is %u (expected 2-4)", early);

	/* While the test holds counter_mutex for 120 ms (both threads would
	 * otherwise iterate twice), no thread may touch the counter: every
	 * increment must happen with the mutex held, taken with K_FOREVER. */
	zassert_equal(k_mutex_lock(&counter_mutex, K_MSEC(500)), 0,
		      "counter_mutex not released within 500 ms");
	uint32_t held = shared_counter;

	k_sleep(K_MSEC(120));
	uint32_t after_hold = shared_counter;

	k_mutex_unlock(&counter_mutex);
	zassert_equal(after_hold, held,
		      "counter changed from %u to %u while counter_mutex was held "
		      "by another thread", held, after_hold);

	/* 5 iterations x 50 ms plus the 120 ms hold: done well before 1 s. */
	k_sleep(K_TIMEOUT_ABS_MS(1000));
	zassert_equal(shared_counter, 10, "counter is %u, expected 10", shared_counter);
	zassert_equal(k_mutex_lock(&counter_mutex, K_NO_WAIT), 0,
		      "counter_mutex is still held after both threads finished");
	k_mutex_unlock(&counter_mutex);

	/* main() must wait for both threads before reporting, then return 0. */
	zassert_equal(k_thread_join(runner, K_MSEC(500)), 0,
		      "main() did not return after both threads finished");
	zassert_equal(main_ret, 0, "main() returned %d", main_ret);
	zassert_equal(counter_at_main_return, 10,
		      "main() returned while the counter was %u: it did not wait "
		      "for both threads", counter_at_main_return);
}

ZTEST_SUITE(threading_002, NULL, NULL, NULL, NULL, NULL);
