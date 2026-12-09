/* Hidden behaviour tests for memory-opt-007 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stdint.h>
#include <zephyr/sys/util.h>

/* The object type is opaque here: only pointers are compared. */
struct my_obj;
void pool_init(void);
struct my_obj *pool_alloc(void);
void pool_free(struct my_obj *obj);

#define SANITY_LIMIT 1024

static struct my_obj *got[SANITY_LIMIT];
static uint8_t bogus[512] __aligned(8);

/* Allocate until NULL; returns the count, pointers in got[]. */
static int fill(void)
{
	int n = 0;

	while (n < SANITY_LIMIT && (got[n] = pool_alloc()) != NULL) {
		n++;
	}
	zassert_true(n < SANITY_LIMIT, "pool_alloc never returned NULL");
	zassert_true(n >= 2, "only %d objects available after pool_init()", n);
	return n;
}

static void before(void *f)
{
	ARG_UNUSED(f);
	pool_init();
}

ZTEST(pool, test_1_exhausts_with_distinct_objects)
{
	int n = fill();

	for (int i = 0; i < n; i++) {
		for (int j = i + 1; j < n; j++) {
			zassert_not_equal(got[i], got[j], "objects %d and %d are the same", i, j);
		}
	}
	zassert_is_null(pool_alloc(), "exhausted pool must keep returning NULL");
}

ZTEST(pool, test_2_freed_object_is_reused)
{
	int n = fill();
	struct my_obj *again;

	pool_free(got[n / 2]);
	again = pool_alloc();
	zassert_equal(again, got[n / 2], "freed object was not handed out again");
	zassert_is_null(pool_alloc(), "only one object was freed");
}

ZTEST(pool, test_3_foreign_pointers_rejected)
{
	fill();
	pool_free((struct my_obj *)bogus);
	pool_free((struct my_obj *)&bogus[256]);
	pool_free(NULL);
	zassert_is_null(pool_alloc(), "pool_free accepted a pointer outside the pool");
}

ZTEST(pool, test_4_full_cycles_keep_capacity)
{
	int n = fill();

	for (int round = 0; round < 5; round++) {
		/* free in a scrambled order, then the whole pool must come back */
		for (int i = 0; i < n; i += 2) {
			pool_free(got[i]);
		}
		for (int i = 1; i < n; i += 2) {
			pool_free(got[i]);
		}
		zassert_equal(fill(), n, "round %d: capacity changed", round);
	}
}

ZTEST(pool, test_5_init_frees_everything)
{
	int n = fill();

	pool_init();
	zassert_equal(fill(), n, "pool_init() did not free every object");
}

/* Pointers just outside the pool array: one element past the end and one
 * before the start. The element stride is the smallest gap between two
 * objects handed out (they all come from one static array).
 */
ZTEST(pool, test_6_out_of_bounds_neighbours_rejected)
{
	int n = fill();
	uintptr_t lo = UINTPTR_MAX, hi = 0, stride = UINTPTR_MAX;

	for (int i = 0; i < n; i++) {
		uintptr_t a = (uintptr_t)got[i];

		lo = MIN(lo, a);
		hi = MAX(hi, a);
		for (int j = 0; j < n; j++) {
			uintptr_t b = (uintptr_t)got[j];

			if (b > a) {
				stride = MIN(stride, b - a);
			}
		}
	}
	zassert_true(stride != UINTPTR_MAX, "objects are not distinct");

	pool_free((struct my_obj *)(hi + stride));
	zassert_is_null(pool_alloc(), "pool_free accepted a pointer one past the end of the pool");
	pool_free((struct my_obj *)(lo - stride));
	zassert_is_null(pool_alloc(), "pool_free accepted a pointer one before the pool");
}

ZTEST_SUITE(pool, NULL, NULL, before, NULL, NULL);
