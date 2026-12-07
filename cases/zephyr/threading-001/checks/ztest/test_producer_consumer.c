/* Hidden behaviour tests for threading-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stdint.h>

#define MAX_SEEN 64

static uint32_t seen[MAX_SEEN];
static atomic_t n_seen;
static atomic_t overflow;

/* The hook the prompt tells the consumer to call. */
void consume_value(uint32_t value)
{
	atomic_val_t i = atomic_inc(&n_seen);

	if (i < MAX_SEEN) {
		seen[i] = value;
	} else {
		atomic_set(&overflow, 1);
	}
}

ZTEST(threading_001, test_values_arrive_in_order_without_gaps)
{
	/* The threads start at boot; give them about a second of work. */
	k_msleep(1050);
	int n = (int)atomic_get(&n_seen);

	zassert_false(atomic_get(&overflow), "far more values than ~100 ms pacing allows");
	zassert_true(n >= 8 && n <= 13, "expected ~11 values in ~1 s, got %d", n);
	for (int i = 0; i < n; i++) {
		zassert_equal(seen[i], (uint32_t)i, "value %d is %u (lost, duplicated or reordered?)",
			      i, seen[i]);
	}
}

ZTEST_SUITE(threading_001, NULL, NULL, NULL, NULL, NULL);
