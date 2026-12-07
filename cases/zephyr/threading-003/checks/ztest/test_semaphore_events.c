/* Hidden behaviour tests for threading-003 (not shown to the model). */
#include <zephyr/ztest.h>

#define MAX_EVENTS 16

static int64_t stamps[MAX_EVENTS];
static atomic_t n_events;

/* The hook the prompt tells the consumer to call per received event. */
void event_received(void)
{
	atomic_val_t i = atomic_inc(&n_events);

	if (i < MAX_EVENTS) {
		stamps[i] = k_uptime_get();
	}
}

ZTEST(threading_003, test_one_event_per_signal_every_200ms)
{
	/* 5 signals at ~200, 400, ..., 1000 ms after boot; wait well past. */
	k_sleep(K_TIMEOUT_ABS_MS(1500));
	int n = (int)atomic_get(&n_events);

	zassert_equal(n, 5, "consumer received %d events, expected exactly 5", n);
	zassert_true(stamps[0] >= 180,
		     "first event at %lld ms: the consumer did not block until "
		     "the producer's first signal (initial count not 0?)",
		     stamps[0]);
	for (int i = 1; i < n; i++) {
		int64_t gap = stamps[i] - stamps[i - 1];

		zassert_true(gap >= 150 && gap <= 260,
			     "event %d arrived %lld ms after the previous one", i, gap);
	}
}

ZTEST_SUITE(threading_003, NULL, NULL, NULL, NULL, NULL);
